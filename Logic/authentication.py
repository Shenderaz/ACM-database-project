from dataclasses import dataclass
from functools import lru_cache
from secrets import token_urlsafe

from werkzeug.security import (
    check_password_hash,
    generate_password_hash
)

from Logic.logic_utils import (
    AccountAccessDenied,
    AuthenticationError,
    ValidationError,
    logic_transaction
)
from Model.user_model import User
from Model.audit_model import AuditAction, AuditEntity, AuditLog


# ============================================================
# AUTHENTICATION CONFIGURATION
# ============================================================

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
PASSWORD_HASH_METHOD = "scrypt:32768:8:1"
LOGIN_ACCOUNT_STATUSES = ("Active", "Pending")
INVALID_CREDENTIALS = "Invalid username or password."
INVALID_SESSION = "Your session is no longer valid."


# ============================================================
# AUTHENTICATION RESULT
# ============================================================

@dataclass(frozen=True)
class AuthenticationResult:

    user_id: int
    session_version: int
    account_status: str
    email_verified: bool

    @property
    def has_full_access(self):

        return (
            self.account_status == "Active"
            and self.email_verified
        )


# ============================================================
# PASSWORD MANAGEMENT
# ============================================================

def validate_password(password):

    if not isinstance(password, str):

        raise ValidationError("Password must be a string.")

    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:

        raise ValidationError(
            "Password must contain between 15 and 128 characters."
        )

    if not password.strip():

        raise ValidationError("Password cannot contain only whitespace.")

    try:

        password.encode("utf-8")

    except UnicodeError as error:

        raise ValidationError("Password contains invalid characters.") from error

    return password


def hash_password(password):

    password = validate_password(password)

    return generate_password_hash(
        password,
        method=PASSWORD_HASH_METHOD
    )


def verify_password(password, password_hash):
    """Verify credentials without applying new-password minimums."""

    if not isinstance(password, str) or not 1 <= len(password) <= MAX_PASSWORD_LENGTH:

        return False

    try:

        User.validate_password_hash(password_hash)

        return check_password_hash(password_hash, password)

    except (ValueError, UnicodeError):

        return False


@lru_cache(maxsize=1)
def _dummy_password_hash():
    """Reduce timing differences for nonexistent accounts."""

    return hash_password(token_urlsafe(32))


# ============================================================
# LOGIN AND SESSION VALIDATION
# ============================================================

def _authentication_result(record):

    return AuthenticationResult(
        user_id=record["id"],
        session_version=record["session_version"],
        account_status=record["account_status"],
        email_verified=record["email_verified_at"] is not None
    )


def authenticate_user(identifier, password):
    """Authenticate credentials and return a credential-free session identity."""

    if (
        not isinstance(identifier, str)
        or not 1 <= len(identifier.strip()) <= 255
        or not isinstance(password, str)
        or not 1 <= len(password) <= MAX_PASSWORD_LENGTH
    ):

        raise AuthenticationError(INVALID_CREDENTIALS)

    record = User.get_for_authentication(identifier)

    if record is None:

        verify_password(password, _dummy_password_hash())

        raise AuthenticationError(INVALID_CREDENTIALS)

    if not verify_password(password, record["password_hash"]):

        raise AuthenticationError(INVALID_CREDENTIALS)

    with logic_transaction() as connection:

        current = User.get_by_id(
            record["id"],
            connection=connection,
            for_update=True
        )

        if (
            current is None
            or current["session_version"] != record["session_version"]
            or current["username"] != record["username"]
            or current["email"] != record["email"]
        ):

            raise AuthenticationError(INVALID_CREDENTIALS)

        if current["account_status"] in ("Suspended", "Disabled"):

            raise AccountAccessDenied(current["account_status"])

        if current["account_status"] not in LOGIN_ACCOUNT_STATUSES:

            raise AuthenticationError(INVALID_CREDENTIALS)

        if current["account_status"] == "Active":

            if not User.update_last_login(
                current["id"],
                expected_session_version=current["session_version"],
                connection=connection
            ):

                raise AuthenticationError(INVALID_CREDENTIALS)

        return _authentication_result(current)


def validate_session(user_id, session_version, connection=None):
    """Recheck session identity. Restricted sessions are not full access."""

    if (
        type(user_id) is not int
        or not 1 <= user_id <= 2147483647
        or type(session_version) is not int
        or not 1 <= session_version <= 4294967295
    ):

        raise AuthenticationError(INVALID_SESSION)

    record = User.get_by_id(user_id, connection=connection)

    if (
        record is not None
        and record["account_status"] in ("Suspended", "Disabled")
        and record["session_version"] == session_version + 1
    ):

        raise AccountAccessDenied(record["account_status"])

    if (
        record is None
        or record["session_version"] != session_version
        or record["account_status"] not in LOGIN_ACCOUNT_STATUSES
    ):

        raise AuthenticationError(INVALID_SESSION)

    return _authentication_result(record)


# ============================================================
# AUTHENTICATED PASSWORD CHANGES
# ============================================================

def change_password(user_id, session_version, current_password, new_password):
    """Change an eligible user's password and invalidate all sessions."""

    identity = validate_session(user_id, session_version)

    if not identity.has_full_access:

        raise AuthenticationError("Full account access is required.")

    validate_password(new_password)

    previous_hash = User.get_password_hash(user_id)

    if not verify_password(current_password, previous_hash):

        raise AuthenticationError("Current password is incorrect.")

    if current_password == new_password:

        raise ValidationError("Choose a different password.")

    new_hash = hash_password(new_password)

    with logic_transaction() as connection:

        record = User.get_by_id(
            user_id,
            connection=connection,
            for_update=True
        )

        if (
            record is None
            or record["session_version"] != session_version
            or not _authentication_result(record).has_full_access
        ):

            raise AuthenticationError(INVALID_SESSION)

        if User.get_password_hash(user_id, connection=connection) != previous_hash:

            raise AuthenticationError(INVALID_SESSION)

        if not User.update_password_hash(
            user_id,
            new_hash,
            connection=connection
        ):

            raise AuthenticationError(INVALID_SESSION)

        AuditLog.record(
            action=AuditAction.PASSWORD_CHANGED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=user_id
        )

    return True
