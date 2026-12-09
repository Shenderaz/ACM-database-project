from Logic.authentication import validate_session
from Logic.logic_utils import (
    AuthenticationError,
    AuthorizationError,
    ValidationError
)
from Model.user_model import User
from Model.role_model import Role
from Model.permission_model import Permission
from Model.restriction_model import PersonRestriction
from Model.donor_model import Donor
from Model.volunteer_model import Volunteer
from Model.attendee_model import Attendee


# ============================================================
# AUTHORIZATION CONFIGURATION
# ============================================================

ACCESS_DENIED = "You do not have permission to perform this action."
FULL_ACCESS_REQUIRED = "An active, verified account is required."
PARTICIPATION_RESTRICTED = "This participation is currently restricted."
PERSON_MODELS = {
    "Donor": Donor,
    "Volunteer": Volunteer,
    "Attendee": Attendee
}


# ============================================================
# SESSION AND ACCOUNT ACCESS
# ============================================================

def require_authenticated(user_id, session_version, connection=None):
    """Allow a valid Active or Pending session, including limited access."""

    return validate_session(user_id, session_version, connection=connection)


def require_full_access(user_id, session_version, connection=None):
    """Require an active account with a verified email address."""

    identity = require_authenticated(user_id, session_version, connection=connection)

    if not identity.has_full_access:

        raise AuthorizationError(FULL_ACCESS_REQUIRED)

    return identity


# ============================================================
# CORE ROLES AND EFFECTIVE PERMISSIONS
# ============================================================

def require_role(user_id, session_version, role_name, connection=None):

    identity = require_full_access(user_id, session_version, connection=connection)

    if not Role.has_role(identity.user_id, role_name, connection=connection):

        raise AuthorizationError(ACCESS_DENIED)

    return identity


def require_permission(user_id, session_version, permission_name, connection=None):

    identity = require_full_access(user_id, session_version, connection=connection)

    try:

        permission_name = Permission.validate_permission_name(permission_name)

    except ValueError as error:

        raise ValidationError(str(error)) from error

    if not Permission.has_permission(identity.user_id, permission_name, connection=connection):

        raise AuthorizationError(ACCESS_DENIED)

    return identity


def _require_permissions(user_id, session_version, permission_names, require_all, connection):

    identity = require_full_access(user_id, session_version, connection=connection)

    if not isinstance(permission_names, (list, tuple, set, frozenset)) or not permission_names:

        raise ValidationError("At least one permission is required.")

    try:

        names = {Permission.validate_permission_name(name) for name in permission_names}

    except ValueError as error:

        raise ValidationError(str(error)) from error

    effective = Permission.get_effective_permission_names(
        identity.user_id,
        connection=connection
    )

    allowed = names.issubset(effective) if require_all else bool(names & effective)

    if not allowed:

        raise AuthorizationError(ACCESS_DENIED)

    return identity


def require_all_permissions(user_id, session_version, permission_names, connection=None):

    return _require_permissions(
        user_id,
        session_version,
        permission_names,
        True,
        connection
    )


def require_any_permission(user_id, session_version, permission_names, connection=None):

    return _require_permissions(
        user_id,
        session_version,
        permission_names,
        False,
        connection
    )


def require_admin(user_id, session_version, permission_name, connection=None):
    """Admin membership alone never bypasses an effective permission denial."""

    identity = require_role(user_id, session_version, "Admin", connection=connection)

    try:

        permission_name = Permission.validate_permission_name(permission_name)

    except ValueError as error:

        raise ValidationError(str(error)) from error

    if not Permission.has_permission(identity.user_id, permission_name, connection=connection):

        raise AuthorizationError(ACCESS_DENIED)

    return identity


# ============================================================
# RECORD OWNERSHIP
# ============================================================

def _validate_id(value):

    if type(value) is not int or not 1 <= value <= 2147483647:

        raise ValidationError("Invalid record identifier.")

    return value


def require_account_owner(user_id, session_version, target_user_id, connection=None):

    identity = require_full_access(user_id, session_version, connection=connection)

    if identity.user_id != _validate_id(target_user_id):

        raise AuthorizationError(ACCESS_DENIED)

    return identity


def _get_person(person_type, person_id, connection):

    if not isinstance(person_type, str) or person_type not in PERSON_MODELS:

        raise ValidationError("Invalid person type.")

    record = PERSON_MODELS[person_type].get_by_id(
        _validate_id(person_id),
        connection=connection
    )

    if record is None:

        raise AuthorizationError(ACCESS_DENIED)

    return record


def require_person_owner(user_id, session_version, person_type, person_id, connection=None):
    """Check the stored account link, never a supplied name or email."""

    identity = require_full_access(user_id, session_version, connection=connection)

    record = _get_person(person_type, person_id, connection)

    owner_id = record["userId"] if person_type == "Attendee" else record.user_id

    if owner_id != identity.user_id:

        raise AuthorizationError(ACCESS_DENIED)

    return record


# ============================================================
# PARTICIPATION RESTRICTIONS
# ============================================================

def require_unrestricted_participation(user_id, session_version, participation_type, connection=None):
    """Check restrictions separately from role and permission authorization."""

    identity = require_full_access(user_id, session_version, connection=connection)

    if participation_type not in ("Donor", "Volunteer", "Attendee"):

        raise ValidationError("Invalid participation type.")

    if PersonRestriction.is_user_restricted(identity.user_id, participation_type, connection=connection):

        raise AuthorizationError(PARTICIPATION_RESTRICTED)

    return identity


def require_unrestricted_person(person_type, person_id, connection=None):
    """Check a legacy person record after the caller authorizes the actor."""

    record = _get_person(person_type, person_id, connection)

    if PersonRestriction.is_person_restricted(person_type, person_id, restriction_type=person_type, connection=connection):

        raise AuthorizationError(PARTICIPATION_RESTRICTED)

    return record


# ============================================================
# TRANSACTIONAL AUTHORIZATION
# ============================================================

def require_transaction_permission(user_id, session_version, permission_name, connection, admin_required=False, target_user_ids=()):
    """Authorize a write before other reads or locks in a fresh transaction.

    Acquire the administrative guard first, then account locks in ID order.
    Callers must retain these locks through the protected operation and commit.
    Target record locks and operation-specific checks remain the responsibility
    of the corresponding write workflow.
    """

    if connection is None or not connection.in_transaction:

        raise RuntimeError("An active shared transaction is required.")

    if type(admin_required) is not bool:

        raise ValidationError("Invalid administrative access requirement.")

    if type(user_id) is not int or not 1 <= user_id <= 2147483647:

        raise AuthenticationError("Your session is no longer valid.")

    if not isinstance(target_user_ids, (tuple, list, set, frozenset)):

        raise ValidationError("Invalid target account identifiers.")

    account_ids = {user_id}
    account_ids.update(_validate_id(value) for value in target_user_ids)

    Role.lock_admin_guard(connection)

    for account_id in sorted(account_ids):

        record = User.get_by_id(account_id, connection=connection, for_update=True)

        if record is None:

            if account_id == user_id:

                raise AuthenticationError("Your session is no longer valid.")

            raise AuthorizationError(ACCESS_DENIED)
    # Locking reads above do not establish a consistent-read snapshot.
    # This helper must be called before any ordinary transaction reads.
    if admin_required:

        return require_admin(
            user_id,
            session_version,
            permission_name,
            connection=connection
        )

    return require_permission(
        user_id,
        session_version,
        permission_name,
        connection=connection
    )
