
import json
import math

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

from contextlib import contextmanager
from Database.database import get_connection
from Model.user_model import User, user_cursor
from Model.role_model import Role
from Model.permission_model import Permission


# ============================================================
# AUDIT CONFIGURATION
# ============================================================

AUDIT_COLUMNS = """
    al.id,
    al.performed_by,
    al.target_user_id,
    al.action,
    al.entity_type,
    al.entity_id,
    al.old_values,
    al.new_values,
    al.created_at
"""

MAX_AUDIT_JSON_BYTES = 65536

MAX_AUDIT_DEPTH = 10

MAX_AUDIT_COLLECTION_SIZE = 500


# ============================================================
# AUDIT ACTION CONFIGURATION
# ============================================================

class AuditAction:

    # Account management

    INITIAL_ADMIN_CREATED = "INITIAL_ADMIN_CREATED"

    ACCOUNT_REGISTERED = "ACCOUNT_REGISTERED"
    ACCOUNT_APPROVED = "ACCOUNT_APPROVED"
    ACCOUNT_REJECTED = "ACCOUNT_REJECTED"
    ACCOUNT_SUSPENDED = "ACCOUNT_SUSPENDED"
    ACCOUNT_RESTORED = "ACCOUNT_RESTORED"
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    ACCOUNT_DELETED = "ACCOUNT_DELETED"

    # Authentication and security

    PASSWORD_CHANGED = "PASSWORD_CHANGED"
    PASSWORD_RESET_REQUESTED = "PASSWORD_RESET_REQUESTED"
    PASSWORD_RESET_COMPLETED = "PASSWORD_RESET_COMPLETED"

    EMAIL_CHANGED = "EMAIL_CHANGED"
    EMAIL_VERIFIED = "EMAIL_VERIFIED"

    PHONE_CHANGED = "PHONE_CHANGED"
    PHONE_VERIFIED = "PHONE_VERIFIED"
    PHONE_VERIFICATION_REVOKED = "PHONE_VERIFICATION_REVOKED"

    # Applications

    APPLICATION_SUBMITTED = "APPLICATION_SUBMITTED"
    APPLICATION_APPROVED = "APPLICATION_APPROVED"
    APPLICATION_REJECTED = "APPLICATION_REJECTED"

    # Authorization roles

    ROLE_ASSIGNED = "ROLE_ASSIGNED"
    ROLE_REMOVED = "ROLE_REMOVED"

    # Individual permissions

    PERMISSION_ALLOWED = "PERMISSION_ALLOWED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    PERMISSION_OVERRIDE_REMOVED = "PERMISSION_OVERRIDE_REMOVED"

    # Contributor roles

    CONTRIBUTOR_ROLE_CREATED = "CONTRIBUTOR_ROLE_CREATED"
    CONTRIBUTOR_ROLE_UPDATED = "CONTRIBUTOR_ROLE_UPDATED"
    CONTRIBUTOR_ROLE_DEACTIVATED = "CONTRIBUTOR_ROLE_DEACTIVATED"
    CONTRIBUTOR_ROLE_REACTIVATED = "CONTRIBUTOR_ROLE_REACTIVATED"

    CONTRIBUTOR_ROLE_ASSIGNED = "CONTRIBUTOR_ROLE_ASSIGNED"
    CONTRIBUTOR_ROLE_REMOVED = "CONTRIBUTOR_ROLE_REMOVED"

    PRIMARY_CONTRIBUTOR_ROLE_CHANGED = (
        "PRIMARY_CONTRIBUTOR_ROLE_CHANGED"
    )

    CONTRIBUTOR_PERMISSION_GRANTED = (
        "CONTRIBUTOR_PERMISSION_GRANTED"
    )

    CONTRIBUTOR_PERMISSION_REVOKED = (
        "CONTRIBUTOR_PERMISSION_REVOKED"
    )

    CONTRIBUTOR_CATEGORY_CREATED = (
        "CONTRIBUTOR_CATEGORY_CREATED"
    )

    CONTRIBUTOR_CATEGORY_UPDATED = (
        "CONTRIBUTOR_CATEGORY_UPDATED"
    )

    CONTRIBUTOR_CATEGORY_ASSIGNED = (
        "CONTRIBUTOR_CATEGORY_ASSIGNED"
    )

    CONTRIBUTOR_CATEGORY_REMOVED = (
        "CONTRIBUTOR_CATEGORY_REMOVED"
    )

    # Restrictions

    RESTRICTION_CREATED = "RESTRICTION_CREATED"
    RESTRICTION_REVOKED = "RESTRICTION_REVOKED"
    RESTRICTION_REPLACED = "RESTRICTION_REPLACED"

    # Profile and preferences

    PROFILE_UPDATED = "PROFILE_UPDATED"
    PREFERENCES_UPDATED = "PREFERENCES_UPDATED"

    NOTIFICATION_PREFERENCES_UPDATED = (
        "NOTIFICATION_PREFERENCES_UPDATED"
    )

    # Person record linking

    DONOR_ACCOUNT_LINKED = "DONOR_ACCOUNT_LINKED"
    DONOR_ACCOUNT_UNLINKED = "DONOR_ACCOUNT_UNLINKED"

    VOLUNTEER_ACCOUNT_LINKED = "VOLUNTEER_ACCOUNT_LINKED"
    VOLUNTEER_ACCOUNT_UNLINKED = "VOLUNTEER_ACCOUNT_UNLINKED"

    ATTENDEE_ACCOUNT_LINKED = "ATTENDEE_ACCOUNT_LINKED"
    ATTENDEE_ACCOUNT_UNLINKED = "ATTENDEE_ACCOUNT_UNLINKED"

    # Organization settings

    ORGANIZATION_SETTINGS_UPDATED = "ORGANIZATION_SETTINGS_UPDATED"

    # General record management

    RECORD_CREATED = "RECORD_CREATED"
    RECORD_UPDATED = "RECORD_UPDATED"
    RECORD_DELETED = "RECORD_DELETED"

    # Notifications

    ANNOUNCEMENT_CREATED = "ANNOUNCEMENT_CREATED"


# ============================================================
# AUDIT ENTITY CONFIGURATION
# ============================================================

class AuditEntity:

    USER = "User"

    ORGANIZATION_SETTINGS = "OrganizationSettings"

    USER_PROFILE = "UserProfile"
    USER_PREFERENCES = "UserPreferences"

    ACCOUNT_APPLICATION = "AccountApplication"

    ROLE = "Role"
    USER_ROLE = "UserRole"

    PERMISSION = "Permission"
    USER_PERMISSION = "UserPermission"

    CONTRIBUTOR_ROLE = "ContributorRole"
    CONTRIBUTOR_CATEGORY = "ContributorCategory"

    USER_CONTRIBUTOR_ROLE = "UserContributorRole"

    CONTRIBUTOR_ROLE_PERMISSION = (
        "ContributorRolePermission"
    )

    CONTRIBUTOR_ROLE_CATEGORY = (
        "ContributorRoleCategory"
    )

    PERSON_RESTRICTION = "PersonRestriction"

    EVENT = "Event"
    EVENT_TYPE = "EventType"

    INVENTORY = "Inventory"
    INVENTORY_CATEGORY = "InventoryCategory"
    EVENT_INVENTORY = "EventInventory"

    DONOR = "Donor"
    VOLUNTEER = "Volunteer"
    ATTENDEE = "Attendee"

    NOTIFICATION = "Notification"

    USER_EVENT_PREFERENCES = "UserEventPreferences"


# ============================================================
# AUDIT DATA SECURITY
# ============================================================

# These fields must never be stored in audit snapshots.
# Field names are normalized before comparison.

SENSITIVE_FIELD_MARKERS = (
    "password",
    "passwd",
    "passphrase",
    "credential",
    "secret",
    "token",
    "apikey",
    "privatekey",
    "authorization",
    "cookie",
    "sessionid",
    "sessionkey",
    "csrf",
    "otp",
    "verificationcode",
    "resetcode",
    "recoverycode",
    "accesstoken",
    "refreshtoken",
    "clientsecret",
    "smtp",
    "connectionstring"
)

# Explicitly approved audit snapshot fields.
#
# Add additional fields deliberately when integrating
# new modules. Do not pass entire database records,
# HTTP requests or form submissions into audit logging.

ALLOWED_AUDIT_FIELDS = frozenset({

    # Record identifiers

    "id",
    "user_id",
    "target_user_id",
    "donor_id",
    "volunteer_id",
    "attendee_id",
    "role_id",
    "permission_id",
    "application_id",
    "requested_role_id",
    "contributor_role_id",
    "category_id",
    "restriction_id",
    "event_id",
    "event_type_id",
    "inventory_id",
    "notification_id",

    # Account information

    "username",
    "account_status",
    "email_verified",
    "email_verified_at",
    "phone_verified",
    "phone_verified_at",
    "email_changed",
    "phone_changed",
    "password_changed",
    "session_version",

    # Profile information

    "volunteer_interest",
    "changed_fields",

    # Applications

    "requested_role",
    "application_status",
    "submitted_at",
    "reviewed_by",
    "reviewed_at",
    "account_activated",
    "account_rejected",

    # Roles and permissions

    "name",
    "role_name",
    "permission_name",
    "assigned_role",
    "module",
    "roles",
    "permissions",
    "is_allowed",
    "individual_override",
    "contributor_assignable",

    # Contributor roles

    "staffing_type",
    "category_type",
    "is_primary",
    "is_active",
    "primary_role_id",

    # Restrictions

    "restriction_type",
    "restriction_status",
    "target_type",
    "target_id",
    "start_date",
    "expiration_date",
    "revoked_by",
    "revoked_at",

    # Preferences

    "preferred_contact",
    "email_notifications",
    "sms_notifications",
    "event_notifications",
    "in_app_notifications",
    "notify_enabled",
    "theme",
    "default_page",
    "admin_view_enabled",

    # Administrative information

    "assigned_by",
    "assigned_at",
    "approved_by",
    "approved_at",
    "modified_by",
    "modified_at",
    "restricted_by",
    "created_at",
    "updated_at",

    # Organization settings

    "support_email",
    "support_phone",
    "support_contact_visible",
    "support_status",

    # General system information

    "status",
    "quantity",
    "previous_quantity",
    "new_quantity",
    "allocation_quantity",
    "notification_type",
    "delivery_status",
    "channel",
    "is_read",
    "count",
    "success"
})


# ============================================================
# AUDIT LOG MODEL
# ============================================================

@dataclass
class AuditLog:

    action: str
    entity_type: str

    performed_by: int | None = None
    target_user_id: int | None = None
    entity_id: int | None = None

    old_values: dict | None = None
    new_values: dict | None = None

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_id(value, field_name="ID"):

        if type(value) is not int or value <= 0:

            raise ValueError(
                f"Invalid {field_name}."
            )

        return value

    @staticmethod
    def validate_action(action):

        if not isinstance(action, str):

            raise ValueError(
                "Audit action must be a string."
            )

        action = action.strip()

        allowed_characters = (
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789_"
        )

        if (
            not action
            or len(action) > 100
            or not action[0].isalpha()
            or any(
                character not in allowed_characters
                for character in action
            )
        ):

            raise ValueError(
                "Invalid audit action format."
            )

        return action

    @staticmethod
    def validate_entity_type(entity_type):

        if not isinstance(entity_type, str):

            raise ValueError(
                "Entity type must be a string."
            )

        entity_type = entity_type.strip()

        allowed_characters = (
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "abcdefghijklmnopqrstuvwxyz"
            "0123456789_"
        )

        if (
            not entity_type
            or len(entity_type) > 50
            or not entity_type[0].isalpha()
            or any(
                character not in allowed_characters
                for character in entity_type
            )
        ):

            raise ValueError(
                "Invalid audit entity type."
            )

        return entity_type

    @staticmethod
    def validate_datetime(value, field_name):

        if value is None:
            return None

        if isinstance(value, str):

            try:

                value = datetime.fromisoformat(value)

            except ValueError as error:

                raise ValueError(
                    f"Invalid {field_name}."
                ) from error

        if not isinstance(value, datetime):

            raise ValueError(
                f"{field_name} must be a datetime."
            )

        if value.utcoffset() is not None:

            value = value.astimezone(
                timezone.utc
            ).replace(tzinfo=None)

        if value.year < 1000:

            raise ValueError(
                f"Invalid {field_name} year."
            )

        return value.replace(microsecond=0)

    # ========================================================
    # SENSITIVE FIELD DETECTION
    # ========================================================

    @staticmethod
    def is_sensitive_field(field_name):

        normalized = "".join(
            character
            for character in field_name.lower()
            if character.isalnum()
        )

        # A boolean password-change indicator is safe.
        if normalized == "passwordchanged":
            return False

        return any(
            marker in normalized
            for marker in SENSITIVE_FIELD_MARKERS
        )

    # ========================================================
    # AUDIT VALUE SANITIZATION
    # ========================================================

    @staticmethod
    def _sanitize_value(value, depth=0):

        if depth > MAX_AUDIT_DEPTH:

            raise ValueError(
                "Audit data exceeds maximum nesting depth."
            )

        if value is None:
            return None

        if isinstance(value, bool):
            return value

        if type(value) is int:
            return value

        if isinstance(value, float):

            if not math.isfinite(value):

                raise ValueError(
                    "Invalid numeric audit value."
                )

            return value

        if isinstance(value, Decimal):

            if not value.is_finite():

                raise ValueError(
                    "Invalid decimal audit value."
                )

            return str(value)

        if isinstance(value, datetime):

            if value.utcoffset() is not None:

                value = value.astimezone(
                    timezone.utc
                )

            else:

                value = value.replace(
                    tzinfo=timezone.utc
                )

            return value.isoformat()

        if isinstance(value, date):
            return value.isoformat()

        if isinstance(value, str):

            if len(value) > 1000:

                raise ValueError(
                    "Audit text value is too long."
                )

            return value

        if isinstance(value, dict):

            if len(value) > MAX_AUDIT_COLLECTION_SIZE:

                raise ValueError(
                    "Audit object contains too many fields."
                )

            sanitized = {}

            for key, item in value.items():

                if not isinstance(key, str):

                    raise ValueError(
                        "Audit field names must be strings."
                    )

                if AuditLog.is_sensitive_field(key):

                    raise ValueError(
                        "Sensitive fields cannot be audited."
                    )

                if key not in ALLOWED_AUDIT_FIELDS:

                    raise ValueError(
                        "Unsupported audit snapshot field."
                    )

                if key == "password_changed":

                    if type(item) is not bool:

                        raise ValueError(
                            "Password change indicator "
                            "must be a boolean."
                        )

                sanitized[key] = (
                    AuditLog._sanitize_value(
                        item,
                        depth + 1
                    )
                )

            return sanitized

        if isinstance(value, (list, tuple)):

            if len(value) > MAX_AUDIT_COLLECTION_SIZE:

                raise ValueError(
                    "Audit collection contains too many items."
                )

            return [
                AuditLog._sanitize_value(
                    item,
                    depth + 1
                )
                for item in value
            ]

        raise ValueError(
            "Unsupported audit data type."
        )

    @staticmethod
    def sanitize_values(values):

        if values is None:
            return None

        if not isinstance(values, dict):

            raise ValueError(
                "Audit snapshots must be dictionaries."
            )

        return AuditLog._sanitize_value(values)

    # ========================================================
    # JSON SERIALIZATION
    # ========================================================

    @staticmethod
    def serialize_values(values):

        if values is None:
            return None

        sanitized = AuditLog.sanitize_values(
            values
        )

        serialized = json.dumps(
            sanitized,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":")
        )

        if (
            len(serialized.encode("utf-8"))
            > MAX_AUDIT_JSON_BYTES
        ):

            raise ValueError(
                "Audit snapshot exceeds maximum size."
            )

        return serialized

    @staticmethod
    def deserialize_values(values):

        if values is None:
            return None

        if isinstance(values, dict):
            return values

        if isinstance(values, (str, bytes, bytearray)):

            return json.loads(values)

        raise ValueError(
            "Unsupported stored audit JSON format."
        )

    # ========================================================
    # MODEL VALIDATION
    # ========================================================

    def validate(self):

        self.action = self.validate_action(
            self.action
        )

        self.entity_type = self.validate_entity_type(
            self.entity_type
        )

        if self.performed_by is not None:

            User.validate_user_id(
                self.performed_by
            )

        if self.target_user_id is not None:

            User.validate_user_id(
                self.target_user_id
            )

        if self.entity_id is not None:

            self.validate_id(
                self.entity_id,
                "entity ID"
            )

        self.old_values = self.sanitize_values(
            self.old_values
        )

        self.new_values = self.sanitize_values(
            self.new_values
        )

    # ========================================================
    # CREATE AUDIT RECORD
    # ========================================================

    def save(self, connection):
        """
        Insert an audit record using an existing
        database transaction.

        This method does not commit independently.

        Only trusted server-side Logic should call
        this method. Actor IDs and snapshot values
        must not be accepted directly from clients.
        """

        if self.id is not None:

            raise ValueError(
                "This audit record already exists."
            )

        self.validate()

        Role._require_transaction(
            connection
        )

        old_values_json = self.serialize_values(
            self.old_values
        )

        new_values_json = self.serialize_values(
            self.new_values
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                INSERT INTO audit_logs (
                    performed_by,
                    target_user_id,
                    action,
                    entity_type,
                    entity_id,
                    old_values,
                    new_values
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s
                )
            """, (
                self.performed_by,
                self.target_user_id,
                self.action,
                self.entity_type,
                self.entity_id,
                old_values_json,
                new_values_json
            ))

            audit_id = cursor.lastrowid

        self.id = audit_id

        return self.id

    # ========================================================
    # AUDIT RECORD CREATION HELPER
    # ========================================================

    @staticmethod
    def record(
        action,
        entity_type,
        connection,
        performed_by=None,
        target_user_id=None,
        entity_id=None,
        old_values=None,
        new_values=None
    ):

        audit_log = AuditLog(
            action=action,
            entity_type=entity_type,
            performed_by=performed_by,
            target_user_id=target_user_id,
            entity_id=entity_id,
            old_values=old_values,
            new_values=new_values
        )

        audit_log.save(
            connection=connection
        )

        return audit_log.id

    # ========================================================
    # BUILD CHANGE SNAPSHOTS
    # ========================================================

    @staticmethod
    def build_changes(old_values, new_values):
        """
        Return only fields whose values have changed.

        Both dictionaries must contain the same keys.
        Callers must explicitly select safe fields.
        """

        old_values = AuditLog.sanitize_values(
            old_values
        )

        new_values = AuditLog.sanitize_values(
            new_values
        )

        if old_values is None or new_values is None:

            raise ValueError(
                "Both audit snapshots are required."
            )

        if old_values.keys() != new_values.keys():

            raise ValueError(
                "Audit snapshots must contain "
                "matching fields."
            )

        previous = {}
        updated = {}

        for key in sorted(old_values):

            if old_values[key] != new_values[key]:

                previous[key] = old_values[key]
                updated[key] = new_values[key]

        return previous, updated

    # ========================================================
    # RECORD CHANGED VALUES ONLY
    # ========================================================

    @staticmethod
    def record_changes(
        action,
        entity_type,
        old_values,
        new_values,
        connection,
        performed_by=None,
        target_user_id=None,
        entity_id=None
    ):

        Role._require_transaction(
            connection
        )

        previous, updated = AuditLog.build_changes(
            old_values,
            new_values
        )

        if not previous:
            return None

        return AuditLog.record(
            action=action,
            entity_type=entity_type,
            connection=connection,
            performed_by=performed_by,
            target_user_id=target_user_id,
            entity_id=entity_id,
            old_values=previous,
            new_values=updated
        )

    # ========================================================
    # AUDIT VIEW AUTHORIZATION
    # ========================================================

    @staticmethod
    def _require_audit_view(
        viewer_id,
        connection
    ):
        """
        Audit logs are restricted to active administrators
        holding the effective audit.view permission.
        """

        User.validate_user_id(viewer_id)

        if not Permission.has_permission(
            viewer_id,
            "audit.view",
            connection=connection
        ):

            raise PermissionError(
                "Audit log access denied."
            )

    # ========================================================
    # AUTHORIZED AUDIT READ CURSOR
    # ========================================================

    @staticmethod
    @contextmanager
    def _audit_read_cursor(
        viewer_id,
        connection=None,
        dictionary=False
    ):
        """
        Provide an authorized database cursor for
        retrieving audit records.

        Authorization and audit retrieval use the
        same database connection.
        """

        owns_connection = connection is None

        if owns_connection:

            connection = get_connection()

        try:

            AuditLog._require_audit_view(
                viewer_id,
                connection
            )

            with user_cursor(
                connection=connection,
                dictionary=dictionary
            ) as cursor:

                yield cursor

        finally:

            if owns_connection:

                connection.close()

    # ========================================================
    # PROCESS RETRIEVED AUDIT RECORD
    # ========================================================

    @staticmethod
    def _process_record(record):

        if record is None:
            return None

        record["old_values"] = (
            AuditLog.deserialize_values(
                record["old_values"]
            )
        )

        record["new_values"] = (
            AuditLog.deserialize_values(
                record["new_values"]
            )
        )

        return record

    # ========================================================
    # RETRIEVE AUDIT RECORD BY ID
    # ========================================================

    @staticmethod
    def get_by_id(
        audit_id,
        viewer_id,
        connection=None
    ):

        AuditLog.validate_id(
            audit_id,
            "audit ID"
        )
        with AuditLog._audit_read_cursor(
            viewer_id=viewer_id,
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {AUDIT_COLUMNS},

                    actor.username
                        AS performed_by_username,

                    target.username
                        AS target_username

                FROM audit_logs al

                LEFT JOIN users actor
                  ON actor.id = al.performed_by

                LEFT JOIN users target
                  ON target.id = al.target_user_id

                WHERE al.id = %s
            """, (
                audit_id,
            ))

            return AuditLog._process_record(
                cursor.fetchone()
            )

    # ========================================================
    # AUDIT SEARCH FILTERS
    # ========================================================

    @staticmethod
    def _build_filters(
        action=None,
        entity_type=None,
        entity_id=None,
        performed_by=None,
        target_user_id=None,
        start_date=None,
        end_date=None,
        search=""
    ):

        conditions = []
        parameters = []

        if action is not None:

            action = AuditLog.validate_action(
                action
            )

            conditions.append(
                "al.action = %s"
            )

            parameters.append(action)

        if entity_type is not None:

            entity_type = (
                AuditLog.validate_entity_type(
                    entity_type
                )
            )

            conditions.append(
                "al.entity_type = %s"
            )

            parameters.append(entity_type)

        if entity_id is not None:

            AuditLog.validate_id(
                entity_id,
                "entity ID"
            )

            if entity_type is None:

                raise ValueError(
                    "Entity type is required "
                    "when filtering by entity ID."
                )

            conditions.append(
                "al.entity_id = %s"
            )

            parameters.append(entity_id)

        if performed_by is not None:

            User.validate_user_id(
                performed_by
            )

            conditions.append(
                "al.performed_by = %s"
            )

            parameters.append(performed_by)

        if target_user_id is not None:

            User.validate_user_id(
                target_user_id
            )

            conditions.append(
                "al.target_user_id = %s"
            )

            parameters.append(target_user_id)

        start_date = AuditLog.validate_datetime(
            start_date,
            "start date"
        )

        end_date = AuditLog.validate_datetime(
            end_date,
            "end date"
        )

        if (
            start_date is not None
            and end_date is not None
            and end_date <= start_date
        ):

            raise ValueError(
                "End date must be after start date."
            )

        if start_date is not None:

            conditions.append(
                "al.created_at >= %s"
            )

            parameters.append(start_date)

        if end_date is not None:

            conditions.append(
                "al.created_at < %s"
            )

            parameters.append(end_date)

        if not isinstance(search, str):

            raise ValueError(
                "Search must be a string."
            )

        search = search.strip()

        if len(search) > 255:

            raise ValueError(
                "Search cannot exceed 255 characters."
            )

        if search:

            search_value = f"%{search}%"

            conditions.append("""
                (
                    al.action LIKE %s
                    OR al.entity_type LIKE %s
                    OR actor.username LIKE %s
                    OR target.username LIKE %s
                )
            """)

            parameters.extend([
                search_value,
                search_value,
                search_value,
                search_value
            ])

        where_clause = ""

        if conditions:

            where_clause = (
                " WHERE "
                + " AND ".join(conditions)
            )

        return where_clause, parameters

    # ========================================================
    # RETRIEVE AUDIT LOGS
    # ========================================================

    @staticmethod
    def get_all(
        viewer_id,
        action=None,
        entity_type=None,
        entity_id=None,
        performed_by=None,
        target_user_id=None,
        start_date=None,
        end_date=None,
        search="",
        sort="newest",
        limit=100,
        offset=0,
        connection=None
    ):

        if type(limit) is not int or not 1 <= limit <= 500:

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        sort_options = {
            "newest": """
                al.created_at DESC,
                al.id DESC
            """,
            "oldest": """
                al.created_at ASC,
                al.id ASC
            """,
            "action": """
                al.action ASC,
                al.created_at DESC,
                al.id DESC
            """,
            "entity": """
                al.entity_type ASC,
                al.created_at DESC,
                al.id DESC
            """
        }

        if (
            not isinstance(sort, str)
            or sort not in sort_options
        ):

            raise ValueError(
                "Invalid audit sorting option."
            )

        where_clause, parameters = (
            AuditLog._build_filters(
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                performed_by=performed_by,
                target_user_id=target_user_id,
                start_date=start_date,
                end_date=end_date,
                search=search
            )
        )

        order_by = sort_options[sort]

        parameters.extend([
            limit,
            offset
        ])

        with AuditLog._audit_read_cursor(
            viewer_id=viewer_id,
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {AUDIT_COLUMNS},

                    actor.username
                        AS performed_by_username,

                    target.username
                        AS target_username

                FROM audit_logs al

                LEFT JOIN users actor
                  ON actor.id = al.performed_by

                LEFT JOIN users target
                  ON target.id = al.target_user_id

                {where_clause}

                ORDER BY {order_by}

                LIMIT %s OFFSET %s
            """, tuple(parameters))

            return [
                AuditLog._process_record(record)
                for record in cursor.fetchall()
            ]

    # ========================================================
    # COUNT AUDIT RECORDS
    # ========================================================

    @staticmethod
    def count(
        viewer_id,
        action=None,
        entity_type=None,
        entity_id=None,
        performed_by=None,
        target_user_id=None,
        start_date=None,
        end_date=None,
        search="",
        connection=None
    ):

        where_clause, parameters = (
            AuditLog._build_filters(
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                performed_by=performed_by,
                target_user_id=target_user_id,
                start_date=start_date,
                end_date=end_date,
                search=search
            )
        )

        with AuditLog._audit_read_cursor(
            viewer_id=viewer_id,
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)

                FROM audit_logs al

                LEFT JOIN users actor
                  ON actor.id = al.performed_by

                LEFT JOIN users target
                  ON target.id = al.target_user_id

                {where_clause}
            """, tuple(parameters))

            return cursor.fetchone()[0]

    # ========================================================
    # USER ACTIVITY HISTORY
    # ========================================================

    @staticmethod
    def get_user_activity(
        user_id,
        viewer_id,
        limit=100,
        offset=0,
        connection=None
    ):
        """
        Retrieve actions performed by a particular user.
        """

        User.validate_user_id(user_id)

        return AuditLog.get_all(
            viewer_id=viewer_id,
            performed_by=user_id,
            limit=limit,
            offset=offset,
            connection=connection
        )

    @staticmethod
    def get_user_history(
        user_id,
        viewer_id,
        limit=100,
        offset=0,
        connection=None
    ):
        """
        Retrieve actions affecting a particular user.
        """

        User.validate_user_id(user_id)

        return AuditLog.get_all(
            viewer_id=viewer_id,
            target_user_id=user_id,
            limit=limit,
            offset=offset,
            connection=connection
        )

    # ========================================================
    # ENTITY AUDIT HISTORY
    # ========================================================

    @staticmethod
    def get_entity_history(
        entity_type,
        entity_id,
        viewer_id,
        limit=100,
        offset=0,
        connection=None
    ):

        return AuditLog.get_all(
            viewer_id=viewer_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
            offset=offset,
            connection=connection
        )

    # ========================================================
    # RECENT AUDIT ACTIVITY
    # ========================================================

    @staticmethod
    def get_recent(
        viewer_id,
        limit=10,
        connection=None
    ):

        return AuditLog.get_all(
            viewer_id=viewer_id,
            sort="newest",
            limit=limit,
            connection=connection
        )

    # ========================================================
    # AVAILABLE AUDIT FILTER OPTIONS
    # ========================================================

    @staticmethod
    def get_actions(
        viewer_id,
        connection=None
    ):

        with AuditLog._audit_read_cursor(
            viewer_id=viewer_id,
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT DISTINCT action
                FROM audit_logs
                ORDER BY action ASC
            """)

            return [
                record[0]
                for record in cursor.fetchall()
            ]

    @staticmethod
    def get_entity_types(
        viewer_id,
        connection=None
    ):

        with AuditLog._audit_read_cursor(
            viewer_id=viewer_id,
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT DISTINCT entity_type
                FROM audit_logs
                ORDER BY entity_type ASC
            """)

            return [
                record[0]
                for record in cursor.fetchall()
            ]


# ============================================================
# END OF AUDIT LOG MODEL
# ============================================================