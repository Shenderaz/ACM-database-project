from dataclasses import dataclass, field

from mysql.connector import IntegrityError
from mysql.connector.errorcode import ER_DUP_ENTRY

from Logic.authentication import (
    hash_password,
    verify_password
)
from Logic.authorization import (
    require_authenticated,
    require_full_access,
    require_admin,
    require_unrestricted_participation,
    require_transaction_permission
)
from Logic.logic_utils import (
    ValidationError,
    AuthenticationError,
    AuthorizationError,
    NotFoundError,
    ConflictError,
    logic_transaction
)
from Model.user_model import User
from Model.user_profile_model import UserProfile
from Model.user_preferences_model import UserPreferences
from Model.account_application_model import AccountApplication
from Model.role_model import Role
from Model.permission_model import Permission
from Model.contributor_role_model import ContributorRole
from Model.restriction_model import PersonRestriction
from Model.token_model import Token, IssuedToken
from Model.audit_model import AuditAction, AuditEntity, AuditLog


# ============================================================
# ACCOUNT MANAGEMENT CONFIGURATION
# ============================================================

PUBLIC_REGISTRATION_ROLES = (
    "Attendee",
    "Donor",
    "Volunteer"
)

SELF_SERVICE_REGISTRATION_ROLES = (
    "Attendee",
    "Donor"
)

DUPLICATE_ACCOUNT = (
    "An account with this username or email address "
    "already exists."
)

ACCOUNT_STATUS_TRANSITIONS = {
    "Suspended": ("Active",),
    "Disabled": ("Active", "Suspended"),
    "Active": ("Suspended", "Disabled")
}

ACCOUNT_STATUS_PERMISSIONS = {
    "Suspended": "users.suspend",
    "Disabled": "users.disable",
    "Active": "users.restore"
}

ACCOUNT_STATUS_AUDIT_ACTIONS = {
    "Suspended": AuditAction.ACCOUNT_SUSPENDED,
    "Disabled": AuditAction.ACCOUNT_DISABLED,
    "Active": AuditAction.ACCOUNT_RESTORED
}

ESSENTIAL_ADMIN_PERMISSIONS = frozenset({
    "users.manage",
    "users.approve",
    "users.reject",
    "users.suspend",
    "users.disable",
    "users.restore",
    "users.assign_roles",
    "users.manage_permissions"
})

PERMISSION_OVERRIDE_STATES = (
    "Inherit",
    "Allow",
    "Deny"
)

PERMISSION_OVERRIDE_AUDIT_ACTIONS = {
    "Inherit": AuditAction.PERMISSION_OVERRIDE_REMOVED,
    "Allow": AuditAction.PERMISSION_ALLOWED,
    "Deny": AuditAction.PERMISSION_DENIED
}

PROFILE_FIELD_UNSET = object()

NOTIFICATION_PREFERENCE_FIELDS = (
    "email_notifications",
    "sms_notifications",
    "event_notifications",
    "in_app_notifications"
)

DEFAULT_LANDING_PAGE = "events"

LANDING_PAGE_PERMISSIONS = {
    "events": (
        "events.view_public",
    )
}

# ============================================================
# ACCOUNT MANAGEMENT RESULTS
# ============================================================

@dataclass(frozen=True)
class RegistrationResult:

    user_id: int
    requested_role: str
    account_status: str
    assigned_role: str | None
    application_id: int | None

    verification_token: IssuedToken = field(
        repr=False
    )

    @property
    def requires_approval(self):

        return self.account_status == "Pending"

    @property
    def requires_email_verification(self):

        return True


@dataclass(frozen=True)
class VolunteerApplicationResult:

    application_id: int
    user_id: int
    application_status: str
    account_status: str
    requested_role: str

    @property
    def requires_approval(self):

        return self.application_status == "Pending"

@dataclass(frozen=True)
class ApplicationReviewResult:

    application_id: int
    user_id: int
    application_status: str
    account_status: str
    assigned_role: str | None = None
    account_activated: bool = False
    account_rejected: bool = False

@dataclass(frozen=True)
class AccountStatusResult:

    user_id: int
    previous_status: str
    account_status: str
    changed: bool

@dataclass(frozen=True)
class AccountRoleResult:

    user_id: int
    role_name: str
    assigned: bool
    changed: bool

@dataclass(frozen=True)
class PermissionOverrideResult:

    user_id: int
    permission_name: str
    previous_state: str
    override_state: str
    is_allowed: bool
    changed: bool

@dataclass(frozen=True)
class ProfileUpdateResult:

    user_id: int
    changed: bool
    changed_fields: tuple[str, ...]

@dataclass(frozen=True)
class AccountCredentialResult:

    user_id: int
    changed: bool
    session_invalidated: bool
    requires_email_verification: bool = False

    verification_token: IssuedToken | None = field(
        default=None,
        repr=False
    )

@dataclass(frozen=True)
class PreferenceUpdateResult:

    user_id: int
    changed: bool
    changed_fields: tuple[str, ...]



# ============================================================
# REGISTRATION VALIDATION
# ============================================================

def validate_registration_role(requested_role):

    if (
        not isinstance(requested_role, str)
        or requested_role not in PUBLIC_REGISTRATION_ROLES
    ):

        raise ValidationError(
            "Invalid registration role."
        )

    return requested_role


def _validate_registration_details(
    username,
    email,
    requested_role,
    first_name,
    last_name,
    phone,
    date_of_birth,
    gender,
    volunteer_interest,
    application_notes
):

    requested_role = validate_registration_role(
        requested_role
    )

    try:

        username = User.validate_username(
            username
        )

        email = User.validate_email(
            email
        )

        first_name = UserProfile.validate_name(
            first_name,
            "First name"
        )

        last_name = UserProfile.validate_name(
            last_name,
            "Last name"
        )

        phone = UserProfile.validate_phone(
            phone
        )

        date_of_birth = UserProfile.validate_date_of_birth(
            date_of_birth
        )

        gender = UserProfile.validate_gender(
            gender
        )

        volunteer_interest = (
            UserProfile.validate_volunteer_interest(
                volunteer_interest
            )
        )

        application_notes = AccountApplication.validate_notes(
            application_notes,
            field_name="Application notes"
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    if requested_role == "Volunteer":

        volunteer_interest = True

    elif application_notes is not None:

        raise ValidationError(
            "Application notes are only permitted "
            "for Volunteer registration."
        )

    return {
        "username": username,
        "email": email,
        "requested_role": requested_role,
        "first_name": first_name,
        "last_name": last_name,
        "phone": phone,
        "date_of_birth": date_of_birth,
        "gender": gender,
        "volunteer_interest": volunteer_interest,
        "application_notes": application_notes
    }


# ============================================================
# ACCOUNT REGISTRATION
# ============================================================

def register_account(
    username,
    email,
    password,
    requested_role,
    first_name,
    last_name,
    phone=None,
    date_of_birth=None,
    gender=None,
    volunteer_interest=False,
    application_notes=None
):
    """
    Register an Attendee, Donor or Volunteer account.

    Attendee and Donor accounts are activated immediately.

    Volunteer accounts remain Pending until an authorized
    Administrator approves their application.

    All accounts require email verification before full
    application access is permitted.

    Account creation, profile creation, default preferences,
    role assignment or application submission, verification
    token issuance and audit recording occur within the
    same database transaction.

    Verification email delivery must occur after the
    registration transaction has successfully committed.
    """

    details = _validate_registration_details(
        username=username,
        email=email,
        requested_role=requested_role,
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        date_of_birth=date_of_birth,
        gender=gender,
        volunteer_interest=volunteer_interest,
        application_notes=application_notes
    )

    password_hash = hash_password(
        password
    )

    with logic_transaction() as connection:

        if (
            User.username_exists(
                details["username"],
                connection=connection
            )
            or User.email_exists(
                details["email"],
                connection=connection
            )
        ):

            raise ConflictError(DUPLICATE_ACCOUNT)

        # ====================================================
        # CREATE ACCOUNT
        # ====================================================

        user = User(
            username=details["username"],
            email=details["email"],
            password_hash=password_hash
        )

        try:

            user_id = user.save(
                connection=connection
            )

        except IntegrityError as error:

            if error.errno == ER_DUP_ENTRY:

                raise ConflictError(
                    DUPLICATE_ACCOUNT
                ) from error

            raise

        # ====================================================
        # CREATE PROFILE AND DEFAULT PREFERENCES
        # ====================================================

        profile = UserProfile(
            user_id=user_id,
            first_name=details["first_name"],
            last_name=details["last_name"],
            phone=details["phone"],
            date_of_birth=details["date_of_birth"],
            gender=details["gender"],
            volunteer_interest=details["volunteer_interest"]
        )

        profile.save(
            connection=connection
        )

        UserPreferences.create_defaults(
            user_id=user_id,
            connection=connection
        )

        # ====================================================
        # PROCESS REGISTRATION ROLE
        # ====================================================

        account_status = "Pending"
        assigned_role = None
        application_id = None

        if requested_role in SELF_SERVICE_REGISTRATION_ROLES:

            User.activate_self_registered_user(
                user_id=user_id,
                role_name=requested_role,
                connection=connection
            )

            account_status = "Active"
            assigned_role = requested_role

        else:

            application = AccountApplication.submit(
                user_id=user_id,
                application_notes=details["application_notes"],
                connection=connection
            )

            application_id = application.id

        # ====================================================
        # ISSUE EMAIL VERIFICATION TOKEN
        # ====================================================

        verification_token = Token.issue_email_verification(
            user_id=user_id,
            connection=connection
        )

        # ====================================================
        # RECORD REGISTRATION AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.ACCOUNT_REGISTERED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=user_id,
            new_values={
                "username": details["username"],
                "account_status": account_status,
                "requested_role": requested_role,
                "email_verified": False
            }
        )

        if assigned_role is not None:

            AuditLog.record(
                action=AuditAction.ROLE_ASSIGNED,
                entity_type=AuditEntity.USER,
                connection=connection,
                target_user_id=user_id,
                entity_id=user_id,
                new_values={
                    "role_name": assigned_role
                }
            )

        if application_id is not None:

            AuditLog.record(
                action=AuditAction.APPLICATION_SUBMITTED,
                entity_type=AuditEntity.ACCOUNT_APPLICATION,
                connection=connection,
                performed_by=user_id,
                target_user_id=user_id,
                entity_id=application_id,
                new_values={
                    "requested_role": "Volunteer",
                    "application_status": "Pending"
                }
            )

        result = RegistrationResult(
            user_id=user_id,
            requested_role=requested_role,
            account_status=account_status,
            assigned_role=assigned_role,
            application_id=application_id,
            verification_token=verification_token
        )

    return result


# ============================================================
# VOLUNTEER APPLICATION SUBMISSION
# ============================================================

def submit_volunteer_application(
    user_id,
    session_version,
    application_notes=None
):
    """
    Allow an existing Active, verified account to apply
    for the Volunteer authorization role.

    Existing account status, roles and permissions are
    preserved while the application awaits review.

    Accounts with the Volunteer role, an existing Pending
    application or an applicable participation restriction
    cannot submit another application.
    """

    require_authenticated(
        user_id,
        session_version
    )

    try:

        application_notes = AccountApplication.validate_notes(
            application_notes,
            field_name="Application notes"
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND VALIDATE AUTHORIZATION
        # ====================================================

        Role.lock_admin_guard(
            connection
        )

        User.get_by_id(
            user_id,
            connection=connection,
            for_update=True
        )

        identity = require_unrestricted_participation(
            user_id=user_id,
            session_version=session_version,
            participation_type="Volunteer",
            connection=connection
        )

        # ====================================================
        # VALIDATE APPLICATION ELIGIBILITY
        # ====================================================

        if Role.has_role(
            identity.user_id,
            "Volunteer",
            connection=connection
        ):

            raise ConflictError(
                "Your account already has the Volunteer role."
            )

        if AccountApplication.has_pending_application(
            identity.user_id,
            connection=connection
        ):

            raise ConflictError(
                "Your account already has a Pending "
                "Volunteer application."
            )

        # ====================================================
        # CREATE VOLUNTEER APPLICATION
        # ====================================================

        application = AccountApplication.submit(
            user_id=identity.user_id,
            application_notes=application_notes,
            connection=connection
        )

        # ====================================================
        # RECORD APPLICATION AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.APPLICATION_SUBMITTED,
            entity_type=AuditEntity.ACCOUNT_APPLICATION,
            connection=connection,
            performed_by=identity.user_id,
            target_user_id=identity.user_id,
            entity_id=application.id,
            new_values={
                "requested_role": "Volunteer",
                "application_status": "Pending"
            }
        )

        result = VolunteerApplicationResult(
            application_id=application.id,
            user_id=identity.user_id,
            application_status="Pending",
            account_status=identity.account_status,
            requested_role="Volunteer"
        )

    return result


# ============================================================
# PERSONAL VOLUNTEER APPLICATION RETRIEVAL
# ============================================================

def get_my_volunteer_applications(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's own Volunteer
    application history.

    Limited-access Active and Pending sessions are
    permitted to retrieve their own applications.

    Administrative review notes are not exposed through
    this personal account workflow.
    """

    with logic_transaction() as connection:

        identity = require_authenticated(
            user_id,
            session_version,
            connection=connection
        )

        applications = AccountApplication.get_by_user_id(
            identity.user_id,
            connection=connection
        )

        return [
            {
                "id": application["id"],
                "requested_role": "Volunteer",
                "application_status": application[
                    "application_status"
                ],
                "submitted_at": application[
                    "submitted_at"
                ],
                "reviewed_at": application[
                    "reviewed_at"
                ]
            }
            for application in applications
        ]


def get_my_latest_volunteer_application(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's latest Volunteer
    application without exposing administrative notes.
    """

    applications = get_my_volunteer_applications(
        user_id=user_id,
        session_version=session_version
    )

    if not applications:

        return None

    return max(
        applications,
        key=lambda application: (
            application["submitted_at"],
            application["id"]
        )
    )

# ============================================================
# ADMINISTRATIVE USER RETRIEVAL
# ============================================================

def get_admin_users(
    user_id,
    session_version,
    search="",
    account_status=None,
    role_name=None,
    email_verified=None,
    sort="newest",
    page=1,
    page_size=25
):
    return _get_admin_account_directory(
        user_id, session_version, search=search,
        account_status=account_status, role_name=role_name,
        email_verified=email_verified, sort=sort, page=page,
        page_size=page_size,
        permission_name="users.manage"
    )


def get_permission_accounts(
    user_id,
    session_version,
    search="",
    account_status=None,
    role_name=None,
    email_verified=None,
    sort="newest",
    page=1,
    page_size=25
):
    return _get_admin_account_directory(
        user_id, session_version, search=search,
        account_status=account_status, role_name=role_name,
        email_verified=email_verified, sort=sort, page=page,
        page_size=page_size,
        permission_name="users.manage_permissions"
    )


def get_contributor_accounts(
    user_id,
    session_version,
    search="",
    account_status=None,
    role_name=None,
    email_verified=None,
    sort="newest",
    page=1,
    page_size=25
):
    return _get_admin_account_directory(
        user_id, session_version, search=search,
        account_status=account_status, role_name=role_name,
        email_verified=email_verified, sort=sort, page=page,
        page_size=page_size,
        permission_name="contributors.assign_roles"
    )


def _get_admin_account_directory(
    user_id,
    session_version,
    search="",
    account_status=None,
    role_name=None,
    email_verified=None,
    sort="newest",
    page=1,
    page_size=25,
    *,
    permission_name
):
    """
    Retrieve a paginated list of user accounts for
    authorized administrative account management.

    Supports combined search, account status, role
    and email verification filters.

    Sensitive authentication information is excluded
    from the returned account records.
    """

    with logic_transaction() as connection:

        # ====================================================
        # ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name=permission_name,
            connection=connection
        )

        # ====================================================
        # VALIDATE LISTING PARAMETERS
        # ====================================================

        if type(page) is not int or page < 1:

            raise ValidationError(
                "Page must be a positive integer."
            )

        if (
            type(page_size) is not int
            or not 1 <= page_size <= 100
        ):

            raise ValidationError(
                "Page size must be between 1 and 100."
            )

        if not isinstance(search, str):

            raise ValidationError(
                "Search must be a string."
            )

        search = search.strip()

        allowed_sorts = (
            "newest",
            "oldest",
            "username",
            "name",
            "status",
            "last_login"
        )

        if sort not in allowed_sorts:

            raise ValidationError(
                "Invalid account sorting option."
            )

        # ====================================================
        # COUNT MATCHING ACCOUNTS
        # ====================================================

        try:

            total_records = User.count(
                search=search,
                account_status=account_status,
                role_name=role_name,
                email_verified=email_verified,
                connection=connection
            )

        except ValueError as error:

            raise ValidationError(str(error)) from error

        # ====================================================
        # CALCULATE PAGINATION
        # ====================================================

        total_pages = max(
            1,
            (total_records + page_size - 1) // page_size
        )

        page = min(
            page,
            total_pages
        )

        offset = (
            (page - 1) * page_size
        )

        # ====================================================
        # RETRIEVE MATCHING ACCOUNTS
        # ====================================================

        records = User.get_all(
            search=search,
            account_status=account_status,
            role_name=role_name,
            email_verified=email_verified,
            sort=sort,
            limit=page_size,
            offset=offset,
            connection=connection
        )

        # ====================================================
        # RETRIEVE ASSIGNED AUTHORIZATION ROLES
        # ====================================================

        user_ids = [
            record["id"]
            for record in records
        ]

        assigned_roles = Role.get_role_names_for_users(
            user_ids,
            connection=connection
        )

        # ====================================================
        # CONSTRUCT SAFE ACCOUNT RECORDS
        # ====================================================

        users = []

        for record in records:

            first_name = record["first_name"]
            last_name = record["last_name"]

            full_name = " ".join(
                name
                for name in (first_name, last_name)
                if name
            ).strip()

            users.append({
                "id": record["id"],
                "username": record["username"],
                "email": record["email"],
                "first_name": first_name,
                "last_name": last_name,
                "full_name": (
                    full_name or record["username"]
                ),
                "account_status": record[
                    "account_status"
                ],
                "email_verified": (
                    record["email_verified_at"]
                    is not None
                ),
                "email_verified_at": record[
                    "email_verified_at"
                ],
                "roles": assigned_roles[
                    record["id"]
                ],
                "created_at": record["created_at"],
                "last_login": record["last_login"],
                "is_current_user": (
                    record["id"] == user_id
                )
            })

        # ====================================================
        # RETURN ADMINISTRATIVE LISTING
        # ====================================================

        return {
            "users": users,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_records": total_records,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
                "first_record": (
                    offset + 1 if users else 0
                ),
                "last_record": (
                    offset + len(users) if users else 0
                )
            },
            "filters": {
                "search": search,
                "account_status": account_status,
                "role_name": role_name,
                "email_verified": email_verified,
                "sort": sort
            }
        }

# ============================================================
# ADMINISTRATIVE ACCOUNT DETAIL RETRIEVAL
# ============================================================

def get_admin_user_details(
    user_id,
    session_version,
    target_user_id
):
    """
    Retrieve an individual account and its associated
    profile and authorization roles for administrative
    account management.

    An active, verified Administrator with the
    users.manage permission is required.

    Sensitive authentication information is excluded.
    """

    with logic_transaction() as connection:

        # ====================================================
        # ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage",
            connection=connection
        )

        # ====================================================
        # VALIDATE TARGET ACCOUNT IDENTIFIER
        # ====================================================

        try:

            User.validate_user_id(
                target_user_id
            )

        except ValueError as error:

            raise ValidationError(str(error)) from error

        # ====================================================
        # RETRIEVE TARGET ACCOUNT
        # ====================================================

        account = User.get_by_id(
            target_user_id,
            connection=connection
        )

        if account is None:

            raise NotFoundError(
                "Account not found."
            )

        # ====================================================
        # RETRIEVE ACCOUNT PROFILE
        # ====================================================

        profile = UserProfile.get_by_user_id(
            target_user_id,
            connection=connection
        )

        # ====================================================
        # RETRIEVE AUTHORIZATION ROLES
        # ====================================================

        roles = Role.get_user_role_names(
            target_user_id,
            connection=connection
        )

        # ====================================================
        # CONSTRUCT SAFE PROFILE INFORMATION
        # ====================================================

        profile_details = None
        full_name = account["username"]

        if profile is not None:

            full_name = " ".join(
                name
                for name in (
                    profile["first_name"],
                    profile["last_name"]
                )
                if name
            ).strip() or account["username"]

            profile_details = {
                "first_name": profile["first_name"],
                "last_name": profile["last_name"],
                "phone": profile["phone"],
                "phone_verified": (
                    profile["phone_verified_at"]
                    is not None
                ),
                "date_of_birth": profile["date_of_birth"],
                "gender": profile["gender"],
                "volunteer_interest": bool(
                    profile["volunteer_interest"]
                )
            }

        # ====================================================
        # RETURN ADMINISTRATIVE ACCOUNT DETAILS
        # ====================================================

        return {
            "id": account["id"],
            "username": account["username"],
            "email": account["email"],
            "full_name": full_name,
            "account_status": account["account_status"],
            "email_verified": (
                account["email_verified_at"] is not None
            ),
            "email_verified_at": account[
                "email_verified_at"
            ],
            "created_at": account["created_at"],
            "last_login": account["last_login"],
            "roles": roles,
            "profile": profile_details,
            "is_current_user": (
                target_user_id == user_id
            )
        }

# ============================================================
# ADMINISTRATIVE APPLICATION RETRIEVAL
# ============================================================

def get_admin_summary(
    user_id,
    session_version
):
    """
    Retrieve aggregate account management statistics
    for the Administration Overview dashboard.

    An active, verified Administrator account with
    the users.manage permission is required.

    All summary counts are retrieved through their
    respective Models within a shared transaction.
    """

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage",
            connection=connection,
            admin_required=True
        )

        # ====================================================
        # RETRIEVE ADMINISTRATIVE SUMMARY COUNTS
        # ====================================================

        return {
            "total_users": User.count(
                connection=connection
            ),
            "active_accounts": User.count(
                account_status="Active",
                connection=connection
            ),
            "pending_applications": AccountApplication.count(
                application_status="Pending",
                connection=connection
            ),
            "active_restrictions": PersonRestriction.count_active(
                connection=connection
            )
        }

def _require_application_review_access(
    user_id,
    session_version,
    connection
):
    """Require an Administrator with approval or rejection permission."""

    try:
        return require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.approve",
            connection=connection
        )
    except AuthorizationError:
        return require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.reject",
            connection=connection
        )


def get_volunteer_applications(
    user_id,
    session_version,
    search="",
    application_status=None,
    account_status=None,
    sort="pending_first",
    limit=100,
    offset=0
):
    """
    Retrieve Volunteer applications for authorized
    administrative review.
    """

    with logic_transaction() as connection:

        _require_application_review_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        return AccountApplication.get_all(
            search=search,
            application_status=application_status,
            account_status=account_status,
            sort=sort,
            limit=limit,
            offset=offset,
            connection=connection
        )


# ADMINISTRATIVE APPLICATION LISTING

def get_admin_volunteer_applications(
    user_id,
    session_version,
    search="",
    application_status=None,
    account_status=None,
    sort="pending_first",
    page=1,
    page_size=25
):
    """Retrieve application records, counts and pagination for review."""

    with logic_transaction() as connection:

        _require_application_review_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        if type(page) is not int or page < 1:

            raise ValidationError("Page must be a positive integer.")

        if type(page_size) is not int or not 1 <= page_size <= 100:

            raise ValidationError("Page size must be between 1 and 100.")

        if not isinstance(search, str):

            raise ValidationError("Search must be a string.")

        search = search.strip()

        try:

            total_records = AccountApplication.count(
                search=search,
                application_status=application_status,
                account_status=account_status,
                connection=connection
            )

            total_pages = max(1, (total_records + page_size - 1) // page_size)
            page = min(page, total_pages)
            offset = (page - 1) * page_size

            applications = AccountApplication.get_all(
                search=search,
                application_status=application_status,
                account_status=account_status,
                sort=sort,
                limit=page_size,
                offset=offset,
                connection=connection
            )

            summary = AccountApplication.get_status_counts(
                connection=connection
            )

        except ValueError as error:

            raise ValidationError(str(error)) from error

        return {
            "applications": applications,
            "summary": summary,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_records": total_records,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
                "first_record": offset + 1 if applications else 0,
                "last_record": offset + len(applications) if applications else 0
            },
            "filters": {
                "search": search,
                "application_status": application_status,
                "account_status": account_status,
                "sort": sort
            }
        }


def get_volunteer_application(
    user_id,
    session_version,
    application_id
):
    """
    Retrieve an individual Volunteer application for
    authorized administrative review.
    """

    with logic_transaction() as connection:

        _require_application_review_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        application = AccountApplication.get_by_id(
            application_id,
            connection=connection
        )

        if application is None:

            raise NotFoundError(
                "Volunteer application not found."
            )

        return application

# ============================================================
# APPLICATION REVIEW VALIDATION
# ============================================================

def _get_application_review_target(
    user_id,
    session_version,
    application_id,
    permission_name
):
    """
    Identify the application owner before beginning
    the protected write transaction.

    The application is retrieved again after transactional
    authorization and account locking.
    """

    require_admin(
        user_id=user_id,
        session_version=session_version,
        permission_name=permission_name
    )

    if (
        type(application_id) is not int
        or not 1 <= application_id <= 2147483647
    ):

        raise ValidationError(
            "Invalid application identifier."
        )

    application = AccountApplication.get_by_id(
        application_id
    )

    if application is None:

        raise NotFoundError(
            "Volunteer application not found."
        )

    target_user_id = application["user_id"]

    if target_user_id == user_id:

        raise AuthorizationError(
            "You cannot review your own application."
        )

    return target_user_id


def _validate_application_review(
    application_id,
    target_user_id,
    connection
):
    """
    Recheck application ownership and status after
    transactional authorization.
    """

    application = AccountApplication.get_by_id(
        application_id,
        connection=connection
    )

    if application is None:

        raise NotFoundError(
            "Volunteer application not found."
        )

    if application["user_id"] != target_user_id:

        raise ConflictError(
            "The application has changed. Please try again."
        )

    if application["application_status"] != "Pending":

        raise ConflictError(
            "This application has already been reviewed."
        )

    return application

# ============================================================
# VOLUNTEER APPLICATION APPROVAL
# ============================================================

def approve_volunteer_application(
    user_id,
    session_version,
    application_id,
    review_notes=None
):
    """
    Approve a Pending Volunteer application.

    Pending registration accounts are activated.

    Existing Active accounts retain their current roles
    and receive the Volunteer authorization role.

    Application approval, role assignment, account
    activation and audit recording are transactional.
    """

    target_user_id = _get_application_review_target(
        user_id=user_id,
        session_version=session_version,
        application_id=application_id,
        permission_name="users.approve"
    )

    try:

        review_notes = AccountApplication.validate_notes(
            review_notes,
            field_name="Review notes"
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.approve",
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        _validate_application_review(
            application_id=application_id,
            target_user_id=target_user_id,
            connection=connection
        )

        # ====================================================
        # VALIDATE APPLICANT ELIGIBILITY
        # ====================================================

        target = User.get_by_id(
            target_user_id,
            connection=connection,
            for_update=True
        )

        if target["account_status"] not in (
            "Pending",
            "Active"
        ):

            raise ConflictError(
                "The applicant's account is not eligible "
                "for approval."
            )

        if target["email_verified_at"] is None:

            raise ConflictError(
                "The applicant must verify their email "
                "address before approval."
            )

        if Role.has_role(
            target_user_id,
            "Volunteer",
            connection=connection
        ):

            raise ConflictError(
                "The applicant already has the Volunteer role."
            )

        if PersonRestriction.is_user_restricted(
            target_user_id,
            "Volunteer",
            connection=connection
        ):

            raise AuthorizationError(
                "The applicant is currently restricted "
                "from Volunteer participation."
            )

        # ====================================================
        # APPROVE APPLICATION
        # ====================================================

        review = AccountApplication.approve(
            application_id=application_id,
            reviewed_by=user_id,
            connection=connection,
            review_notes=review_notes
        )

        # ====================================================
        # RECORD APPLICATION APPROVAL
        # ====================================================

        AuditLog.record(
            action=AuditAction.APPLICATION_APPROVED,
            entity_type=AuditEntity.ACCOUNT_APPLICATION,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=application_id,
            old_values={
                "application_status": "Pending"
            },
            new_values={
                "application_status": "Approved",
                "requested_role": "Volunteer"
            }
        )

        # ====================================================
        # RECORD VOLUNTEER ROLE ASSIGNMENT
        # ====================================================

        AuditLog.record(
            action=AuditAction.ROLE_ASSIGNED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=target_user_id,
            new_values={
                "role_name": "Volunteer"
            }
        )

        # ====================================================
        # RECORD ACCOUNT ACTIVATION
        # ====================================================

        if review["account_activated"]:

            AuditLog.record(
                action=AuditAction.ACCOUNT_APPROVED,
                entity_type=AuditEntity.USER,
                connection=connection,
                performed_by=user_id,
                target_user_id=target_user_id,
                entity_id=target_user_id,
                old_values={
                    "account_status": "Pending"
                },
                new_values={
                    "account_status": "Active"
                }
            )

        result = ApplicationReviewResult(
            application_id=application_id,
            user_id=target_user_id,
            application_status=review["application_status"],
            account_status=review["account_status"],
            assigned_role=review["assigned_role"],
            account_activated=review["account_activated"]
        )

    return result

# ============================================================
# VOLUNTEER APPLICATION REJECTION
# ============================================================

def reject_volunteer_application(
    user_id,
    session_version,
    application_id,
    review_notes
):
    """
    Reject a Pending Volunteer application.

    Pending registration accounts become Rejected.

    Existing accounts retain their current account
    status, roles and permissions.

    Rejection requires administrative review notes.

    Application rejection, account status changes and
    audit recording are transactional.
    """

    target_user_id = _get_application_review_target(
        user_id=user_id,
        session_version=session_version,
        application_id=application_id,
        permission_name="users.reject"
    )

    try:

        review_notes = AccountApplication.validate_notes(
            review_notes,
            field_name="Review notes",
            required=True
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.reject",
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        _validate_application_review(
            application_id=application_id,
            target_user_id=target_user_id,
            connection=connection
        )

        # ====================================================
        # REJECT APPLICATION
        # ====================================================

        review = AccountApplication.reject(
            application_id=application_id,
            reviewed_by=user_id,
            review_notes=review_notes,
            connection=connection
        )

        # ====================================================
        # RECORD APPLICATION REJECTION
        # ====================================================

        AuditLog.record(
            action=AuditAction.APPLICATION_REJECTED,
            entity_type=AuditEntity.ACCOUNT_APPLICATION,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=application_id,
            old_values={
                "application_status": "Pending"
            },
            new_values={
                "application_status": "Rejected",
                "requested_role": "Volunteer"
            }
        )

        # ====================================================
        # RECORD ACCOUNT REJECTION
        # ====================================================

        if review["account_rejected"]:

            AuditLog.record(
                action=AuditAction.ACCOUNT_REJECTED,
                entity_type=AuditEntity.USER,
                connection=connection,
                performed_by=user_id,
                target_user_id=target_user_id,
                entity_id=target_user_id,
                old_values={
                    "account_status": "Pending"
                },
                new_values={
                    "account_status": "Rejected"
                }
            )

        result = ApplicationReviewResult(
            application_id=application_id,
            user_id=target_user_id,
            application_status=review["application_status"],
            account_status=review["account_status"],
            account_rejected=review["account_rejected"]
        )

    return result

# ============================================================
# ADMINISTRATOR PROTECTION
# ============================================================

def _is_usable_admin(user_id, connection):
    """
    Determine whether an account is an Active, verified
    Administrator with essential management permissions.
    """

    record = User.get_by_id(
        user_id,
        connection=connection
    )

    if (
        record is None
        or record["account_status"] != "Active"
        or record["email_verified_at"] is None
    ):

        return False

    if not Role.has_role(
        user_id,
        "Admin",
        connection=connection
    ):

        return False

    effective_permissions = (
        Permission.get_effective_permission_names(
            user_id,
            connection=connection
        )
    )

    return ESSENTIAL_ADMIN_PERMISSIONS.issubset(
        effective_permissions
    )


def _ensure_another_usable_admin_exists(
    target_user_id,
    connection
):
    """
    Ensure another usable Administrator exists.

    The caller must hold the administrative guard
    throughout the protected transaction.
    """

    if (
        connection is None
        or not connection.in_transaction
    ):

        raise RuntimeError(
            "Administrator protection requires "
            "an active shared transaction."
        )

    limit = 100
    offset = 0

    while True:

        administrators = Role.get_users_by_role(
            role_name="Admin",
            account_status="Active",
            limit=limit,
            offset=offset,
            connection=connection
        )

        for administrator in administrators:

            administrator_id = administrator["user_id"]

            if administrator_id == target_user_id:

                continue

            if _is_usable_admin(
                administrator_id,
                connection
            ):

                return

        if len(administrators) < limit:

            break

        offset += limit

    raise ConflictError(
        "This operation would remove the last "
        "usable Administrator."
    )


def _ensure_usable_admin_removal_safe(
    target_user_id,
    connection
):
    """
    Prevent removal of the last usable Administrator.

    The caller must acquire the administrative guard
    before performing ordinary transaction reads and
    retain the guard through the protected operation.
    """

    if (
        connection is None
        or not connection.in_transaction
    ):

        raise RuntimeError(
            "Administrator protection requires "
            "an active shared transaction."
        )

    if not _is_usable_admin(
        target_user_id,
        connection
    ):

        return

    _ensure_another_usable_admin_exists(
        target_user_id,
        connection
    )

# ============================================================
# ACCOUNT STATUS MANAGEMENT
# ============================================================

def _change_account_status(
    user_id,
    session_version,
    target_user_id,
    account_status
):
    """
    Apply an authorized account status transition.

    Administrative authorization, account locking,
    lifecycle validation, Administrator protection
    and audit recording occur within one transaction.
    """

    if (
        not isinstance(account_status, str)
        or account_status not in ACCOUNT_STATUS_TRANSITIONS
    ):

        raise ValidationError(
            "Invalid account status transition."
        )

    permission_name = ACCOUNT_STATUS_PERMISSIONS[
        account_status
    ]

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name=permission_name,
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        # ====================================================
        # VALIDATE ACCOUNT STATUS TRANSITION
        # ====================================================

        target = User.get_by_id(
            target_user_id,
            connection=connection,
            for_update=True
        )

        previous_status = target["account_status"]

        if (
            user_id == target_user_id
            and account_status in (
                "Suspended",
                "Disabled"
            )
        ):

            raise AuthorizationError(
                "You cannot suspend or disable "
                "your own account."
            )

        if previous_status == account_status:

            return AccountStatusResult(
                user_id=target_user_id,
                previous_status=previous_status,
                account_status=account_status,
                changed=False
            )

        allowed_previous_statuses = (
            ACCOUNT_STATUS_TRANSITIONS[
                account_status
            ]
        )

        if previous_status not in allowed_previous_statuses:

            raise ConflictError(
                "The requested account status "
                "transition is not permitted."
            )

        # ====================================================
        # PROTECT ADMINISTRATIVE ACCESS
        # ====================================================

        if account_status in (
            "Suspended",
            "Disabled"
        ):

            Role.ensure_admin_removal_safe(
                target_user_id,
                connection=connection
            )

            _ensure_usable_admin_removal_safe(
                target_user_id,
                connection=connection
            )

        # ====================================================
        # APPLY ACCOUNT STATUS CHANGE
        # ====================================================

        if account_status == "Active":

            changed = User.restore(
                user_id=target_user_id,
                connection=connection
            )

        else:

            changed = User.update_account_status(
                user_id=target_user_id,
                account_status=account_status,
                connection=connection
            )

        if not changed:

            raise ConflictError(
                "The account status could not be changed."
            )

        # ====================================================
        # RECORD ACCOUNT STATUS AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=ACCOUNT_STATUS_AUDIT_ACTIONS[
                account_status
            ],
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=target_user_id,
            old_values={
                "account_status": previous_status
            },
            new_values={
                "account_status": account_status
            }
        )

        result = AccountStatusResult(
            user_id=target_user_id,
            previous_status=previous_status,
            account_status=account_status,
            changed=True
        )

    return result


# ============================================================
# ACCOUNT SUSPENSION
# ============================================================

def suspend_account(
    user_id,
    session_version,
    target_user_id
):
    """
    Suspend an Active account.

    Existing roles, permission overrides and historical
    account information are preserved.
    """

    return _change_account_status(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        account_status="Suspended"
    )


# ============================================================
# ACCOUNT DISABLING
# ============================================================

def disable_account(
    user_id,
    session_version,
    target_user_id
):
    """
    Disable an Active or Suspended account.

    Historical account information and authorization
    assignments are preserved.
    """

    return _change_account_status(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        account_status="Disabled"
    )


# ============================================================
# ACCOUNT RESTORATION
# ============================================================

def restore_account(
    user_id,
    session_version,
    target_user_id
):
    """
    Restore an eligible Suspended or Disabled account.

    Existing authorization assignments are retained.

    Previously cancelled notification deliveries
    are not reactivated.
    """

    return _change_account_status(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        account_status="Active"
    )

# ============================================================
# AUTHORIZATION ROLE MANAGEMENT VALIDATION
# ============================================================

def _validate_account_role(role_name):

    if (
        not isinstance(role_name, str)
        or role_name not in (
            "Attendee",
            "Donor",
            "Volunteer",
            "Admin"
        )
    ):

        raise ValidationError(
            "Invalid authorization role."
        )

    return role_name

# ============================================================
# AUTHORIZATION ROLE ASSIGNMENT
# ============================================================

def assign_account_role(
    user_id,
    session_version,
    target_user_id,
    role_name
):
    """
    Assign an authorization role to an eligible Active
    account.

    Volunteer role assignment must occur through the
    Volunteer application approval workflow.

    Administrators cannot modify their own authorization
    role assignments.

    Role assignment and audit recording occur within
    the same database transaction.
    """

    role_name = _validate_account_role(
        role_name
    )

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.assign_roles",
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        # ====================================================
        # VALIDATE ROLE ASSIGNMENT
        # ====================================================

        if user_id == target_user_id:

            raise AuthorizationError(
                "You cannot modify your own "
                "authorization roles."
            )

        target = User.get_by_id(
            target_user_id,
            connection=connection,
            for_update=True
        )

        if target["account_status"] != "Active":

            raise ConflictError(
                "Authorization roles can only be "
                "assigned to Active accounts."
            )

        if Role.has_role(
            target_user_id,
            role_name,
            connection=connection
        ):

            return AccountRoleResult(
                user_id=target_user_id,
                role_name=role_name,
                assigned=True,
                changed=False
            )

        if role_name == "Volunteer":

            raise AuthorizationError(
                "The Volunteer role must be assigned "
                "through application approval."
            )

        # ====================================================
        # ASSIGN AUTHORIZATION ROLE
        # ====================================================

        changed = Role.assign_role(
            user_id=target_user_id,
            role_name=role_name,
            assigned_by=user_id,
            connection=connection
        )

        if not changed:
            raise ConflictError(
                "The authorization role could not be assigned."
            )


        # ================================================
        # RECORD ROLE ASSIGNMENT AUDIT ACTIVITY
        # ================================================

        AuditLog.record(
            action=AuditAction.ROLE_ASSIGNED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=target_user_id,
            new_values={
                "role_name": role_name
            }
        )

        result = AccountRoleResult(
            user_id=target_user_id,
            role_name=role_name,
            assigned=True,
            changed=changed
        )

    return result

# ============================================================
# AUTHORIZATION ROLE REMOVAL
# ============================================================

def remove_account_role(
    user_id,
    session_version,
    target_user_id,
    role_name
):
    """
    Remove an existing authorization role.

    Administrators cannot modify their own authorization
    role assignments.

    The last core authorization role and the last usable
    Administrator must remain protected.

    Role removal and audit recording occur within
    the same database transaction.
    """

    role_name = _validate_account_role(
        role_name
    )

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.assign_roles",
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        # ====================================================
        # VALIDATE ROLE REMOVAL
        # ====================================================

        if user_id == target_user_id:

            raise AuthorizationError(
                "You cannot modify your own "
                "authorization roles."
            )

        current_roles = Role.get_user_role_names(
            target_user_id,
            connection=connection
        )

        if role_name not in current_roles:

            return AccountRoleResult(
                user_id=target_user_id,
                role_name=role_name,
                assigned=False,
                changed=False
            )

        if len(current_roles) <= 1:

            raise ConflictError(
                "The last authorization role "
                "cannot be removed."
            )

        # ====================================================
        # PROTECT ADMINISTRATIVE ACCESS
        # ====================================================

        was_usable_admin = _is_usable_admin(
            target_user_id,
            connection=connection
        )

        if role_name == "Admin":

            Role.ensure_admin_removal_safe(
                target_user_id,
                connection=connection
            )

            _ensure_usable_admin_removal_safe(
                target_user_id,
                connection=connection
            )

        # ====================================================
        # REMOVE AUTHORIZATION ROLE
        # ====================================================

        changed = Role.remove_role(
            user_id=target_user_id,
            role_name=role_name,
            removed_by=user_id,
            connection=connection
        )

        if not changed:
            raise ConflictError(
                "The authorization role could not be removed."
            )

        if was_usable_admin and not _is_usable_admin(
            target_user_id,
            connection=connection
        ):
            _ensure_another_usable_admin_exists(
                target_user_id,
                connection=connection
            )


        # ================================================
        # RECORD ROLE REMOVAL AUDIT ACTIVITY
        # ================================================

        AuditLog.record(
            action=AuditAction.ROLE_REMOVED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=target_user_id,
            old_values={
                "role_name": role_name
            }
        )

        result = AccountRoleResult(
            user_id=target_user_id,
            role_name=role_name,
            assigned=False,
            changed=changed
        )

    return result

# ============================================================
# INDIVIDUAL PERMISSION MANAGEMENT VALIDATION
# ============================================================

def _validate_permission_override_state(override_state):

    if (
        not isinstance(override_state, str)
        or override_state not in PERMISSION_OVERRIDE_STATES
    ):

        raise ValidationError(
            "Invalid permission override state."
        )

    return override_state


def _get_permission_override_state(override):

    if override is None:

        return "Inherit"

    if bool(override["is_allowed"]):

        return "Allow"

    return "Deny"

# ============================================================
# ADMINISTRATIVE PERMISSION RETRIEVAL
# ============================================================

def get_account_permission_details(
    user_id,
    session_version,
    target_user_id
):
    """
    Retrieve individual permission overrides, inherited
    permissions and effective permission information
    for administrative account management.
    """

    with logic_transaction() as connection:

        require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage_permissions",
            connection=connection
        )

        try:

            User.validate_user_id(
                target_user_id
            )

        except ValueError as error:

            raise ValidationError(str(error)) from error

        target = User.get_by_id(
            target_user_id,
            connection=connection
        )

        if target is None:

            raise NotFoundError(
                "Account not found."
            )

        return Permission.get_permission_details(
            target_user_id,
            connection=connection
        )

# ACCOUNT PERMISSION PAGE

def get_account_permission_page(
    user_id,
    session_version,
    target_user_id
):

    with logic_transaction() as connection:

        require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage_permissions",
            connection=connection
        )

        try:
            User.validate_user_id(target_user_id)
        except ValueError as error:
            raise ValidationError(str(error)) from error

        target = User.get_by_id(
            target_user_id,
            connection=connection
        )

        if target is None:
            raise NotFoundError("Account not found.")

        profile = UserProfile.get_by_user_id(
            target_user_id,
            connection=connection
        ) or {}

        full_name = " ".join(
            name for name in (
                profile.get("first_name"),
                profile.get("last_name")
            ) if name
        ).strip() or target["username"]

        return {
            "account": {
                "id": target_user_id,
                "username": target["username"],
                "email": target["email"],
                "full_name": full_name,
                "account_status": target["account_status"],
                "email_verified": target["email_verified_at"] is not None,
                "is_current_user": user_id == target_user_id,
                "roles": Role.get_user_role_names(
                    target_user_id,
                    connection=connection
                )
            },
            "contributor_roles": ContributorRole.get_user_roles(
                target_user_id,
                active_only=False,
                connection=connection
            ),
            "permissions": Permission.get_permission_details(
                target_user_id,
                connection=connection
            )
        }


# ============================================================
# INDIVIDUAL PERMISSION OVERRIDE MANAGEMENT
# ============================================================

def set_account_permission_override(
    user_id,
    session_version,
    target_user_id,
    permission_name,
    override_state
):
    """
    Set an individual permission override to Inherit,
    Allow or Deny.

    Protected administrative permissions cannot receive
    individual Allow or Deny overrides.

    Existing legacy protected overrides may be removed.

    Administrators cannot modify their own overrides.

    Permission changes, Administrator protection and
    audit recording occur within one transaction.
    """

    override_state = _validate_permission_override_state(
        override_state
    )

    try:

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # TRANSACTIONAL ADMINISTRATIVE AUTHORIZATION
        # ====================================================

        require_transaction_permission(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage_permissions",
            connection=connection,
            admin_required=True,
            target_user_ids=(target_user_id,)
        )

        # ====================================================
        # VALIDATE PERMISSION MODIFICATION
        # ====================================================

        if user_id == target_user_id:

            raise AuthorizationError(
                "You cannot modify your own "
                "permission overrides."
            )

        permission = Permission.get_by_name(
            permission_name,
            connection=connection
        )

        if permission is None:

            raise NotFoundError(
                "Permission not found."
            )

        if (
            override_state != "Inherit"
            and Permission.is_protected_permission(
                permission_name
            )
        ):

            raise AuthorizationError(
                "Protected administrative permissions "
                "cannot be individually overridden."
            )

        target = User.get_by_id(
            target_user_id,
            connection=connection,
            for_update=True
        )

        if (
            override_state != "Inherit"
            and target["account_status"] != "Active"
        ):

            raise ConflictError(
                "Permission overrides can only be "
                "assigned to Active accounts."
            )

        # ====================================================
        # RETRIEVE EXISTING PERMISSION OVERRIDE
        # ====================================================

        existing_override = Permission.get_user_override(
            user_id=target_user_id,
            permission_name=permission_name,
            connection=connection
        )

        previous_state = _get_permission_override_state(
            existing_override
        )

        previous_is_allowed = Permission.has_permission(
            target_user_id,
            permission_name,
            connection=connection
        )

        if previous_state == override_state:

            return PermissionOverrideResult(
                user_id=target_user_id,
                permission_name=permission_name,
                previous_state=previous_state,
                override_state=override_state,
                is_allowed=previous_is_allowed,
                changed=False
            )

        # ====================================================
        # CHECK EXISTING ADMINISTRATIVE CAPABILITY
        # ====================================================

        was_usable_admin = _is_usable_admin(
            target_user_id,
            connection=connection
        )

        # ====================================================
        # APPLY PERMISSION OVERRIDE
        # ====================================================

        if override_state == "Inherit":

            changed = Permission.remove_user_override(
                user_id=target_user_id,
                permission_name=permission_name,
                modified_by=user_id,
                connection=connection
            )

        else:

            changed = Permission.set_user_override(
                user_id=target_user_id,
                permission_name=permission_name,
                is_allowed=(override_state == "Allow"),
                modified_by=user_id,
                connection=connection
            )

        if not changed:

            raise ConflictError(
                "The permission override could not "
                "be changed."
            )

        # ====================================================
        # PROTECT ADMINISTRATIVE ACCESS
        # ====================================================

        if (
            was_usable_admin
            and not _is_usable_admin(
                target_user_id,
                connection=connection
            )
        ):

            _ensure_another_usable_admin_exists(
                target_user_id,
                connection=connection
            )

        # ====================================================
        # RETRIEVE UPDATED EFFECTIVE PERMISSION
        # ====================================================

        is_allowed = Permission.has_permission(
            target_user_id,
            permission_name,
            connection=connection
        )

        # ====================================================
        # RECORD PERMISSION OVERRIDE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=PERMISSION_OVERRIDE_AUDIT_ACTIONS[
                override_state
            ],
            entity_type=AuditEntity.USER_PERMISSION,
            connection=connection,
            performed_by=user_id,
            target_user_id=target_user_id,
            entity_id=permission["id"],
            old_values={
                "permission_name": permission_name,
                "individual_override": (
                    None
                    if previous_state == "Inherit"
                    else previous_state == "Allow"
                ),
                "is_allowed": previous_is_allowed
            },
            new_values={
                "permission_name": permission_name,
                "individual_override": (
                    None
                    if override_state == "Inherit"
                    else override_state == "Allow"
                ),
                "is_allowed": is_allowed
            }
        )

        result = PermissionOverrideResult(
            user_id=target_user_id,
            permission_name=permission_name,
            previous_state=previous_state,
            override_state=override_state,
            is_allowed=is_allowed,
            changed=True
        )

    return result

# ============================================================
# INDIVIDUAL PERMISSION ALLOW
# ============================================================

def allow_account_permission(
    user_id,
    session_version,
    target_user_id,
    permission_name
):
    """
    Explicitly allow an individual permission.
    """

    return set_account_permission_override(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        permission_name=permission_name,
        override_state="Allow"
    )


# ============================================================
# INDIVIDUAL PERMISSION DENY
# ============================================================

def deny_account_permission(
    user_id,
    session_version,
    target_user_id,
    permission_name
):
    """
    Explicitly deny an individual permission.
    """

    return set_account_permission_override(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        permission_name=permission_name,
        override_state="Deny"
    )


# ============================================================
# INDIVIDUAL PERMISSION OVERRIDE REMOVAL
# ============================================================

def remove_account_permission_override(
    user_id,
    session_version,
    target_user_id,
    permission_name
):
    """
    Remove an individual permission override and return
    the permission to its inherited state.
    """

    return set_account_permission_override(
        user_id=user_id,
        session_version=session_version,
        target_user_id=target_user_id,
        permission_name=permission_name,
        override_state="Inherit"
    )

# ============================================================
# PERSONAL PROFILE RETRIEVAL
# ============================================================

def get_my_profile(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's own account and
    personal profile information.

    Full account access is required.
    """

    with logic_transaction() as connection:

        identity = require_full_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        account = User.get_by_id(
            identity.user_id,
            connection=connection
        )

        profile = UserProfile.get_by_user_id(
            identity.user_id,
            connection=connection
        )

        if profile is None:

            raise NotFoundError(
                "User profile not found."
            )

        return {
            "user_id": identity.user_id,
            "username": account["username"],
            "email": account["email"],
            "account_status": account["account_status"],
            "email_verified": (
                account["email_verified_at"] is not None
            ),
            "first_name": profile["first_name"],
            "last_name": profile["last_name"],
            "phone": profile["phone"],
            "phone_verified": (
                profile["phone_verified_at"] is not None
            ),
            "date_of_birth": profile["date_of_birth"],
            "gender": profile["gender"],
            "volunteer_interest": bool(
                profile["volunteer_interest"]
            ),
            "roles": Role.get_user_role_names(
                identity.user_id,
                connection=connection
            )
        }

# ============================================================
# PERSONAL PROFILE VALIDATION
# ============================================================

def _validate_profile_updates(
    first_name,
    last_name,
    date_of_birth,
    gender
):

    updates = {}

    try:

        if first_name is not PROFILE_FIELD_UNSET:

            updates["first_name"] = (
                UserProfile.validate_name(
                    first_name,
                    "First name"
                )
            )

        if last_name is not PROFILE_FIELD_UNSET:

            updates["last_name"] = (
                UserProfile.validate_name(
                    last_name,
                    "Last name"
                )
            )

        if date_of_birth is not PROFILE_FIELD_UNSET:

            updates["date_of_birth"] = (
                UserProfile.validate_date_of_birth(
                    date_of_birth
                )
            )

        if gender is not PROFILE_FIELD_UNSET:

            updates["gender"] = (
                UserProfile.validate_gender(
                    gender
                )
            )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    return updates

# ============================================================
# PERSONAL PROFILE UPDATES
# ============================================================

def update_my_profile(
    user_id,
    session_version,
    first_name=PROFILE_FIELD_UNSET,
    last_name=PROFILE_FIELD_UNSET,
    date_of_birth=PROFILE_FIELD_UNSET,
    gender=PROFILE_FIELD_UNSET
):
    """
    Update the authenticated user's own personal profile.

    Omitted fields retain their existing values.

    Account and profile rows are locked before existing
    profile information is retrieved and modified.

    Personal information is excluded from audit values.

    Profile updates and audit recording occur within
    the same database transaction.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    updates = _validate_profile_updates(
        first_name=first_name,
        last_name=last_name,
        date_of_birth=date_of_birth,
        gender=gender
    )

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND VALIDATE AUTHORIZATION
        # ====================================================

        existing_profile = _lock_my_profile(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        # ====================================================
        # IDENTIFY MODIFIED PROFILE FIELDS
        # ====================================================

        changed_fields = tuple(
            field_name
            for field_name, value in updates.items()
            if existing_profile[field_name] != value
        )

        if not changed_fields:

            return ProfileUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # PRESERVE EXISTING PROFILE INFORMATION
        # ====================================================

        profile_values = {
            "first_name": existing_profile["first_name"],
            "last_name": existing_profile["last_name"],
            "phone": existing_profile["phone"],
            "date_of_birth": existing_profile["date_of_birth"],
            "gender": existing_profile["gender"],
            "volunteer_interest": bool(
                existing_profile["volunteer_interest"]
            )
        }

        profile_values.update(
            updates
        )

        profile = UserProfile(
            id=existing_profile["id"],
            user_id=user_id,
            first_name=profile_values["first_name"],
            last_name=profile_values["last_name"],
            phone=profile_values["phone"],
            date_of_birth=profile_values["date_of_birth"],
            gender=profile_values["gender"],
            volunteer_interest=profile_values[
                "volunteer_interest"
            ]
        )

        # ====================================================
        # UPDATE USER PROFILE
        # ====================================================

        changed = profile.update(
            connection=connection
        )

        if not changed:
            raise ConflictError(
                "The user profile could not be updated."
            )

        # ====================================================
        # RECORD PROFILE UPDATE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PROFILE_UPDATED,
            entity_type=AuditEntity.USER_PROFILE,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_profile["id"],
            new_values={
                "changed_fields": list(
                    changed_fields
                )
            }
        )

        result = ProfileUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=changed_fields
        )

    return result

# ============================================================
# ACCOUNT CREDENTIAL CHANGE VALIDATION
# ============================================================

def _confirm_current_password(
    user_id,
    session_version,
    current_password
):
    """
    Confirm the authenticated user's current password
    before beginning a credential change transaction.
    """

    identity = require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    password_hash = User.get_password_hash(
        identity.user_id
    )

    if (
        password_hash is None
        or not verify_password(
            current_password,
            password_hash
        )
    ):

        raise AuthenticationError(
            "The current password is incorrect."
        )

    return password_hash


def _lock_credential_change_account(
    user_id,
    session_version,
    confirmed_password_hash,
    connection
):
    """
    Lock the account and revalidate authentication
    before modifying account credentials.

    The password must remain unchanged since the
    initial password confirmation.
    """

    Role.lock_admin_guard(
        connection
    )

    account = User.get_by_id(
        user_id,
        connection=connection,
        for_update=True
    )

    require_full_access(
        user_id=user_id,
        session_version=session_version,
        connection=connection
    )

    current_password_hash = User.get_password_hash(
        user_id,
        connection=connection
    )

    if current_password_hash != confirmed_password_hash:

        raise AuthenticationError(
            "Your account credentials have changed. "
            "Please sign in again."
        )

    return account

# ============================================================
# PERSONAL USERNAME CHANGE
# ============================================================

def change_my_username(
    user_id,
    session_version,
    new_username,
    current_password
):
    """
    Change the authenticated user's username.

    Current password confirmation is required.

    Username changes invalidate existing sessions.

    Account modification and audit recording occur
    within the same database transaction.
    """

    confirmed_password_hash = _confirm_current_password(
        user_id=user_id,
        session_version=session_version,
        current_password=current_password
    )

    try:

        new_username = User.validate_username(
            new_username
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND REVALIDATE AUTHENTICATION
        # ====================================================

        account = _lock_credential_change_account(
            user_id=user_id,
            session_version=session_version,
            confirmed_password_hash=confirmed_password_hash,
            connection=connection
        )

        previous_username = account["username"]

        if previous_username == new_username:

            return AccountCredentialResult(
                user_id=user_id,
                changed=False,
                session_invalidated=False
            )

        # ====================================================
        # UPDATE ACCOUNT USERNAME
        # ====================================================

        try:

            changed = User.update_username(
                user_id=user_id,
                username=new_username,
                connection=connection
            )

        except IntegrityError as error:

            if error.errno == ER_DUP_ENTRY:

                raise ConflictError(
                    DUPLICATE_ACCOUNT
                ) from error

            raise

        if not changed:

            raise ConflictError(
                "The username could not be changed."
            )

        # ====================================================
        # INVALIDATE EXISTING ACCOUNT SESSIONS
        # ====================================================

        new_session_version = User.increment_session_version(
            user_id=user_id,
            connection=connection
        )

        if new_session_version is None:
            raise ConflictError(
                "Existing account sessions could not be invalidated."
            )

        # ====================================================
        # RECORD USERNAME CHANGE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PROFILE_UPDATED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=user_id,
            old_values={
                "username": previous_username
            },
            new_values={
                "username": new_username
            }
        )

        result = AccountCredentialResult(
            user_id=user_id,
            changed=True,
            session_invalidated=True
        )

    return result

# ============================================================
# PERSONAL EMAIL ADDRESS CHANGE
# ============================================================

def change_my_email(
    user_id,
    session_version,
    new_email,
    current_password
):
    """
    Change the authenticated user's email address.

    Current password confirmation is required.

    Email changes invalidate existing verification,
    sessions and outstanding security tokens.

    A new email verification token is issued within
    the protected account modification transaction.

    Verification email delivery must occur after
    the transaction has successfully committed.
    """

    confirmed_password_hash = _confirm_current_password(
        user_id=user_id,
        session_version=session_version,
        current_password=current_password
    )

    try:

        new_email = User.validate_email(
            new_email
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND REVALIDATE AUTHENTICATION
        # ====================================================

        account = _lock_credential_change_account(
            user_id=user_id,
            session_version=session_version,
            confirmed_password_hash=confirmed_password_hash,
            connection=connection
        )

        previous_email = account["email"]

        if previous_email == new_email:

            return AccountCredentialResult(
                user_id=user_id,
                changed=False,
                session_invalidated=False
            )

        # ====================================================
        # PROTECT ADMINISTRATIVE ACCESS
        # ====================================================

        _ensure_usable_admin_removal_safe(
            user_id,
            connection=connection
        )

        # ====================================================
        # UPDATE ACCOUNT EMAIL ADDRESS
        # ====================================================

        try:

            changed = User.update_email(
                user_id=user_id,
                email=new_email,
                connection=connection
            )

        except IntegrityError as error:

            if error.errno == ER_DUP_ENTRY:

                raise ConflictError(
                    DUPLICATE_ACCOUNT
                ) from error

            raise

        if not changed:

            raise ConflictError(
                "The email address could not be changed."
            )

        # ====================================================
        # ISSUE NEW EMAIL VERIFICATION TOKEN
        # ====================================================

        verification_token = Token.issue_email_verification(
            user_id=user_id,
            connection=connection
        )

        # ====================================================
        # RECORD EMAIL CHANGE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.EMAIL_CHANGED,
            entity_type=AuditEntity.USER,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=user_id,
            old_values={
                "email_verified": True
            },
            new_values={
                "email_changed": True,
                "email_verified": False
            }
        )

        result = AccountCredentialResult(
            user_id=user_id,
            changed=True,
            session_invalidated=True,
            requires_email_verification=True,
            verification_token=verification_token
        )

    return result

# ============================================================
# PERSONAL PROFILE TRANSACTION LOCKING
# ============================================================

def _lock_my_profile(
    user_id,
    session_version,
    connection
):
    """
    Lock the authenticated user's account and profile.

    Full account access is revalidated after acquiring
    the account lock.

    The caller must provide an active shared transaction.
    """

    if (
        connection is None
        or not connection.in_transaction
    ):

        raise RuntimeError(
            "Profile locking requires an active "
            "shared transaction."
        )

    Role.lock_admin_guard(
        connection
    )

    User.get_by_id(
        user_id,
        connection=connection,
        for_update=True
    )

    identity = require_full_access(
        user_id=user_id,
        session_version=session_version,
        connection=connection
    )

    profile = UserProfile.get_by_user_id(
        identity.user_id,
        connection=connection,
        for_update=True
    )

    if profile is None:

        raise NotFoundError(
            "User profile not found."
        )

    return profile

# ============================================================
# PERSONAL PHONE NUMBER MANAGEMENT
# ============================================================

def change_my_phone(
    user_id,
    session_version,
    new_phone
):
    """
    Change or remove the authenticated user's phone number.

    Changing the phone number invalidates existing phone
    verification, disables SMS notifications and cancels
    outstanding SMS deliveries through the Profile Model.

    Unrelated profile information is preserved.

    Phone numbers are excluded from audit values.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    try:

        new_phone = UserProfile.validate_phone(
            new_phone
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND PROFILE
        # ====================================================

        existing_profile = _lock_my_profile(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        previous_phone = existing_profile["phone"]

        # ====================================================
        # DETECT UNCHANGED PHONE NUMBER
        # ====================================================

        if previous_phone == new_phone:

            return ProfileUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # PRESERVE EXISTING PROFILE INFORMATION
        # ====================================================

        profile = UserProfile(
            id=existing_profile["id"],
            user_id=user_id,
            first_name=existing_profile["first_name"],
            last_name=existing_profile["last_name"],
            phone=new_phone,
            date_of_birth=existing_profile["date_of_birth"],
            gender=existing_profile["gender"],
            volunteer_interest=bool(
                existing_profile["volunteer_interest"]
            )
        )

        # ====================================================
        # UPDATE PHONE NUMBER
        # ====================================================

        changed = profile.update(
            connection=connection
        )

        if not changed:

            raise ConflictError(
                "The phone number could not be changed."
            )

        # ====================================================
        # RECORD PHONE CHANGE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PROFILE_UPDATED,
            entity_type=AuditEntity.USER_PROFILE,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_profile["id"],
            old_values={
                "phone_verified": (
                    existing_profile["phone_verified_at"]
                    is not None
                )
            },
            new_values={
                "changed_fields": ["phone"],
                "phone_changed": True,
                "phone_verified": False
            }
        )

        result = ProfileUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=("phone",)
        )

    return result

# ============================================================
# PERSONAL VOLUNTEER INTEREST MANAGEMENT
# ============================================================

def update_my_volunteer_interest(
    user_id,
    session_version,
    volunteer_interest
):
    """
    Update the authenticated user's Volunteer interest.

    Volunteer interest is informational only.

    Changing Volunteer interest does not submit an
    application, assign or remove authorization roles,
    or modify contributor assignments.

    The modification and audit recording occur within
    the same database transaction.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    try:

        volunteer_interest = (
            UserProfile.validate_volunteer_interest(
                volunteer_interest
            )
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT AND PROFILE
        # ====================================================

        existing_profile = _lock_my_profile(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        previous_interest = bool(
            existing_profile["volunteer_interest"]
        )

        # ====================================================
        # DETECT UNCHANGED VOLUNTEER INTEREST
        # ====================================================

        if previous_interest == volunteer_interest:

            return ProfileUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # UPDATE VOLUNTEER INTEREST
        # ====================================================

        changed = UserProfile.update_volunteer_interest(
            user_id=user_id,
            volunteer_interest=volunteer_interest,
            connection=connection
        )

        if not changed:

            raise ConflictError(
                "Volunteer interest could not be changed."
            )

        # ====================================================
        # RECORD VOLUNTEER INTEREST AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PROFILE_UPDATED,
            entity_type=AuditEntity.USER_PROFILE,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_profile["id"],
            old_values={
                "volunteer_interest": previous_interest
            },
            new_values={
                "volunteer_interest": volunteer_interest
            }
        )

        result = ProfileUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=("volunteer_interest",)
        )

    return result

# ============================================================
# PERSONAL PREFERENCE TRANSACTION LOCKING
# ============================================================

def _lock_my_preferences(
    user_id,
    session_version,
    connection
):
    """
    Lock the authenticated user's account, profile
    and preferences.

    Full account access is revalidated after acquiring
    the account lock.

    The caller must provide an active shared transaction.
    """

    _lock_my_profile(
        user_id=user_id,
        session_version=session_version,
        connection=connection
    )

    preferences = UserPreferences.get_by_user_id(
        user_id=user_id,
        connection=connection,
        for_update=True
    )

    if preferences is None:

        raise NotFoundError(
            "User preferences not found."
        )

    return preferences

# ============================================================
# PERSONAL NOTIFICATION PREFERENCE RETRIEVAL
# ============================================================

def get_my_notification_preferences(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's notification
    preferences and contact verification status.

    Unrelated account preferences are excluded.
    """

    with logic_transaction() as connection:

        identity = require_full_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        preferences = UserPreferences.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if preferences is None:

            raise NotFoundError(
                "User preferences not found."
            )

        profile = UserProfile.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if profile is None:

            raise NotFoundError(
                "User profile not found."
            )

        return {
            "user_id": identity.user_id,
            "email_notifications": bool(
                preferences["email_notifications"]
            ),
            "sms_notifications": bool(
                preferences["sms_notifications"]
            ),
            "event_notifications": bool(
                preferences["event_notifications"]
            ),
            "in_app_notifications": bool(
                preferences["in_app_notifications"]
            ),
            "email_verified": identity.email_verified,
            "phone_verified": bool(
                profile["phone"]
                and profile["phone_verified_at"] is not None
            )
        }
# ============================================================
# PERSONAL NOTIFICATION PREFERENCE VALIDATION
# ============================================================

def _validate_notification_preference_updates(
    email_notifications,
    sms_notifications,
    event_notifications,
    in_app_notifications
):
    """
    Validate explicitly supplied notification preferences.

    Omitted preferences remain unchanged.
    """

    requested_preferences = {
        "email_notifications": email_notifications,
        "sms_notifications": sms_notifications,
        "event_notifications": event_notifications,
        "in_app_notifications": in_app_notifications
    }

    updates = {}

    try:

        for field_name in NOTIFICATION_PREFERENCE_FIELDS:

            value = requested_preferences[field_name]

            if value is PROFILE_FIELD_UNSET:

                continue

            updates[field_name] = (
                UserPreferences.validate_boolean(
                    value,
                    field_name
                )
            )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    return updates

# ============================================================
# PERSONAL NOTIFICATION PREFERENCE MANAGEMENT
# ============================================================

def update_my_notification_preferences(
    user_id,
    session_version,
    email_notifications=PROFILE_FIELD_UNSET,
    sms_notifications=PROFILE_FIELD_UNSET,
    event_notifications=PROFILE_FIELD_UNSET,
    in_app_notifications=PROFILE_FIELD_UNSET
):
    """
    Update explicitly supplied notification preferences.

    Unrelated preferences remain unchanged.

    External notification eligibility and cancellation
    of outstanding deliveries are enforced through the
    User Preferences Model.

    Preference modifications and audit recording occur
    within the same database transaction.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    updates = _validate_notification_preference_updates(
        email_notifications=email_notifications,
        sms_notifications=sms_notifications,
        event_notifications=event_notifications,
        in_app_notifications=in_app_notifications
    )

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT, PROFILE AND PREFERENCES
        # ====================================================

        existing_preferences = _lock_my_preferences(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        # ====================================================
        # DETECT ACTUAL PREFERENCE CHANGES
        # ====================================================

        changed_fields = tuple(
            field_name
            for field_name, value in updates.items()
            if bool(
                existing_preferences[field_name]
            ) != value
        )

        if not changed_fields:

            return PreferenceUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        changed_preferences = {
            field_name: updates[field_name]
            for field_name in changed_fields
        }

        # ====================================================
        # UPDATE NOTIFICATION PREFERENCES
        # ====================================================

        try:

            changed = (
                UserPreferences.update_notification_preferences(
                    user_id=user_id,
                    connection=connection,
                    **changed_preferences
                )
            )

        except PermissionError as error:

            raise AuthorizationError(
                str(error)
            ) from error

        except ValueError as error:

            raise ValidationError(
                str(error)
            ) from error

        if not changed:

            raise ConflictError(
                "Notification preferences could not "
                "be updated."
            )

        # ====================================================
        # PREPARE AUDIT VALUES
        # ====================================================

        old_values = {
            field_name: bool(
                existing_preferences[field_name]
            )
            for field_name in changed_fields
        }

        new_values = {
            field_name: changed_preferences[field_name]
            for field_name in changed_fields
        }

        # ====================================================
        # RECORD NOTIFICATION PREFERENCE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=(
                AuditAction.NOTIFICATION_PREFERENCES_UPDATED
            ),
            entity_type=AuditEntity.USER_PREFERENCES,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_preferences["id"],
            old_values=old_values,
            new_values=new_values
        )

        result = PreferenceUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=changed_fields
        )

    return result

# ============================================================
# PERSONAL PREFERRED CONTACT RETRIEVAL
# ============================================================

def get_my_preferred_contact(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's preferred contact
    method and associated contact availability.

    Contact preference does not grant notification
    eligibility or establish contact verification.
    """

    with logic_transaction() as connection:

        identity = require_full_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        preferences = UserPreferences.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if preferences is None:

            raise NotFoundError(
                "User preferences not found."
            )

        profile = UserProfile.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if profile is None:

            raise NotFoundError(
                "User profile not found."
            )

        preferred_contact = preferences[
            "preferred_contact"
        ]

        phone_present = bool(
            profile["phone"]
        )

        phone_verified = bool(
            phone_present
            and profile["phone_verified_at"] is not None
        )

        warning = None

        if preferred_contact == "Phone":

            if not phone_present:

                warning = (
                    "No phone number is associated "
                    "with your account."
                )

        elif preferred_contact == "SMS":

            if not phone_present:

                warning = (
                    "Add a phone number before using "
                    "SMS communication."
                )

            elif not phone_verified:

                warning = (
                    "Verify your phone number before "
                    "using SMS communication."
                )

        return {
            "user_id": identity.user_id,
            "preferred_contact": preferred_contact,
            "email_verified": identity.email_verified,
            "phone_present": phone_present,
            "phone_verified": phone_verified,
            "contact_warning": warning
        }

# ============================================================
# PERSONAL PREFERRED CONTACT MANAGEMENT
# ============================================================

def update_my_preferred_contact(
    user_id,
    session_version,
    preferred_contact
):
    """
    Update the authenticated user's preferred contact
    method.

    Notification subscriptions, contact verification,
    authorization roles and unrelated preferences
    remain unchanged.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    try:

        preferred_contact = (
            UserPreferences.validate_preferred_contact(
                preferred_contact
            )
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT, PROFILE AND PREFERENCES
        # ====================================================

        existing_preferences = _lock_my_preferences(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        previous_contact = existing_preferences[
            "preferred_contact"
        ]

        # ====================================================
        # DETECT UNCHANGED PREFERENCE
        # ====================================================

        if previous_contact == preferred_contact:

            return PreferenceUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # UPDATE PREFERRED CONTACT
        # ====================================================

        changed = UserPreferences.update_preferred_contact(
            user_id=user_id,
            preferred_contact=preferred_contact,
            connection=connection
        )

        if not changed:

            raise ConflictError(
                "Preferred contact could not be updated."
            )

        # ====================================================
        # RECORD PREFERENCE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PREFERENCES_UPDATED,
            entity_type=AuditEntity.USER_PREFERENCES,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_preferences["id"],
            old_values={
                "preferred_contact": previous_contact
            },
            new_values={
                "preferred_contact": preferred_contact
            }
        )

        result = PreferenceUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=("preferred_contact",)
        )

    return result

# ============================================================
# DEFAULT LANDING PAGE AUTHORIZATION
# ============================================================

def _get_accessible_landing_pages(
    user_id,
    connection
):
    """
    Retrieve recognized landing pages that the user
    currently has permission to access.

    Effective permissions include applicable role
    permissions and individual permission overrides.

    The caller must establish account authorization.
    """

    effective_permissions = set(
        Permission.get_effective_permission_names(
            user_id,
            connection=connection
        )
    )

    return tuple(
        page_name
        for page_name, required_permissions
        in LANDING_PAGE_PERMISSIONS.items()
        if all(
            permission_name in effective_permissions
            for permission_name in required_permissions
        )
    )


def _resolve_landing_page(
    preferred_page,
    accessible_pages
):
    """
    Resolve a recognized and authorized landing page.

    Return None when no registered landing page
    is available to the user.
    """

    if preferred_page in accessible_pages:

        return preferred_page

    if DEFAULT_LANDING_PAGE in accessible_pages:

        return DEFAULT_LANDING_PAGE

    if accessible_pages:

        return accessible_pages[0]

    return None

# ============================================================
# PERSONAL DEFAULT LANDING PAGE RETRIEVAL
# ============================================================

def get_my_default_page(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's stored default
    landing page and currently accessible alternatives.

    Resolve a safe fallback without modifying the
    stored preference.
    """

    with logic_transaction() as connection:

        identity = require_full_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        preferences = UserPreferences.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if preferences is None:

            raise NotFoundError(
                "User preferences not found."
            )

        preferred_page = preferences[
            "default_page"
        ]

        accessible_pages = _get_accessible_landing_pages(
            user_id=identity.user_id,
            connection=connection
        )

        resolved_page = _resolve_landing_page(
            preferred_page=preferred_page,
            accessible_pages=accessible_pages
        )

        return {
            "user_id": identity.user_id,
            "default_page": preferred_page,
            "resolved_page": resolved_page,
            "available_pages": accessible_pages,
            "fallback_required": (
                resolved_page != preferred_page
            )
        }

# ============================================================
# PERSONAL DEFAULT LANDING PAGE MANAGEMENT
# ============================================================

def update_my_default_page(
    user_id,
    session_version,
    default_page
):
    """
    Update the authenticated user's default landing page.

    Only recognized and currently authorized internal
    page identifiers may be stored.

    Preference modification and audit recording occur
    within the same database transaction.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    # ========================================================
    # VALIDATE PAGE IDENTIFIER
    # ========================================================

    try:

        default_page = (
            UserPreferences.validate_default_page(
                default_page
            )
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    if default_page not in LANDING_PAGE_PERMISSIONS:

        raise ValidationError(
            "Invalid default landing page."
        )

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT, PROFILE AND PREFERENCES
        # ====================================================

        existing_preferences = _lock_my_preferences(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        # ====================================================
        # VERIFY PAGE AUTHORIZATION
        # ====================================================

        accessible_pages = _get_accessible_landing_pages(
            user_id=user_id,
            connection=connection
        )

        if default_page not in accessible_pages:

            raise AuthorizationError(
                "You do not have permission to access "
                "the selected landing page."
            )

        previous_page = existing_preferences[
            "default_page"
        ]

        # ====================================================
        # DETECT UNCHANGED PREFERENCE
        # ====================================================

        if previous_page == default_page:

            return PreferenceUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # UPDATE DEFAULT LANDING PAGE
        # ====================================================

        changed = UserPreferences.update_default_page(
            user_id=user_id,
            default_page=default_page,
            connection=connection
        )

        if not changed:

            raise ConflictError(
                "Default landing page could not "
                "be updated."
            )

        # ====================================================
        # RECORD PREFERENCE AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PREFERENCES_UPDATED,
            entity_type=AuditEntity.USER_PREFERENCES,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_preferences["id"],
            old_values={
                "default_page": previous_page
            },
            new_values={
                "default_page": default_page
            }
        )

        result = PreferenceUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=("default_page",)
        )

    return result

# ============================================================
# PERSONAL ADMINISTRATIVE VIEW RETRIEVAL
# ============================================================

def get_my_admin_view(
    user_id,
    session_version
):
    """
    Retrieve the authenticated user's administrative
    view preference and eligibility.

    Administrative view controls presentation only.
    It never grants authorization roles or permissions.

    A stored administrative view preference is ignored
    when the user no longer possesses the Admin role.
    """

    with logic_transaction() as connection:

        # ====================================================
        # VERIFY ACCOUNT ACCESS
        # ====================================================

        identity = require_full_access(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        # ====================================================
        # RETRIEVE PREFERENCES
        # ====================================================

        preferences = UserPreferences.get_by_user_id(
            user_id=identity.user_id,
            connection=connection
        )

        if preferences is None:

            raise NotFoundError(
                "User preferences not found."
            )

        # ====================================================
        # VERIFY ADMINISTRATIVE ROLE
        # ====================================================

        is_admin = Role.has_role(
            identity.user_id,
            "Admin",
            connection=connection
        )

        stored_admin_view = bool(
            preferences["admin_view_enabled"]
        )

        effective_admin_view = bool(
            is_admin and stored_admin_view
        )

        # ====================================================
        # RETURN ADMINISTRATIVE VIEW INFORMATION
        # ====================================================

        return {
            "user_id": identity.user_id,
            "is_admin": bool(is_admin),
            "can_enable_admin_view": bool(is_admin),
            "stored_admin_view_enabled": stored_admin_view,
            "admin_view_enabled": effective_admin_view
        }

# ============================================================
# PERSONAL ADMINISTRATIVE VIEW MANAGEMENT
# ============================================================

def update_my_admin_view(
    user_id,
    session_version,
    admin_view_enabled
):
    """
    Update the authenticated user's administrative
    view preference.

    Only users with full account access and the Admin
    role may enable administrative view.

    Disabling administrative view does not revoke
    authorization roles or permissions.

    Preference modification and audit recording occur
    within the same database transaction.
    """

    require_full_access(
        user_id=user_id,
        session_version=session_version
    )

    # ========================================================
    # VALIDATE ADMINISTRATIVE VIEW PREFERENCE
    # ========================================================

    try:

        admin_view_enabled = (
            UserPreferences.validate_boolean(
                admin_view_enabled,
                "Administrative view"
            )
        )

    except ValueError as error:

        raise ValidationError(str(error)) from error

    with logic_transaction() as connection:

        # ====================================================
        # LOCK ACCOUNT, PROFILE AND PREFERENCES
        # ====================================================

        existing_preferences = _lock_my_preferences(
            user_id=user_id,
            session_version=session_version,
            connection=connection
        )

        # ====================================================
        # VERIFY ADMINISTRATIVE VIEW ELIGIBILITY
        # ====================================================

        if admin_view_enabled:

            if not Role.has_role(
                user_id,
                "Admin",
                connection=connection
            ):

                raise AuthorizationError(
                    "Only administrators can enable "
                    "administrative view."
                )

        previous_admin_view = bool(
            existing_preferences["admin_view_enabled"]
        )

        # ====================================================
        # DETECT UNCHANGED PREFERENCE
        # ====================================================

        if previous_admin_view == admin_view_enabled:

            return PreferenceUpdateResult(
                user_id=user_id,
                changed=False,
                changed_fields=()
            )

        # ====================================================
        # UPDATE ADMINISTRATIVE VIEW
        # ====================================================

        try:

            changed = UserPreferences.update_admin_view(
                user_id=user_id,
                admin_view_enabled=admin_view_enabled,
                connection=connection
            )

        except PermissionError as error:

            raise AuthorizationError(
                str(error)
            ) from error

        except ValueError as error:

            raise ValidationError(
                str(error)
            ) from error

        if not changed:

            raise ConflictError(
                "Administrative view preference "
                "could not be updated."
            )

        # ====================================================
        # RECORD ADMINISTRATIVE VIEW AUDIT ACTIVITY
        # ====================================================

        AuditLog.record(
            action=AuditAction.PREFERENCES_UPDATED,
            entity_type=AuditEntity.USER_PREFERENCES,
            connection=connection,
            performed_by=user_id,
            target_user_id=user_id,
            entity_id=existing_preferences["id"],
            old_values={
                "admin_view_enabled": previous_admin_view
            },
            new_values={
                "admin_view_enabled": admin_view_enabled
            }
        )

        result = PreferenceUpdateResult(
            user_id=user_id,
            changed=True,
            changed_fields=("admin_view_enabled",)
        )

    return result


# CORE ROLE PERMISSION REFERENCE

def get_core_role_permission_reference(user_id, session_version):

    with logic_transaction() as connection:

        require_admin(
            user_id=user_id,
            session_version=session_version,
            permission_name="users.manage_permissions",
            connection=connection
        )

        roles = Role.get_all(connection=connection)
        permissions = Permission.get_all(connection=connection)
        grants = {
            role["name"]: {
                permission["name"]
                for permission in Permission.get_role_permissions(
                    role["name"], connection=connection
                )
            }
            for role in roles
        }

        return {
            "roles": roles,
            "permissions": [
                dict(permission, protected=Permission.is_protected_permission(permission["name"]))
                for permission in permissions
            ],
            "grants": grants
        }


# PROTECTED PERMISSION REFERENCE

def get_protected_permission_reference(user_id, session_version):

    reference = get_core_role_permission_reference(user_id, session_version)

    return {
        "roles": reference["roles"],
        "permissions": [
            permission for permission in reference["permissions"]
            if permission["protected"]
        ],
        "grants": reference["grants"]
    }
