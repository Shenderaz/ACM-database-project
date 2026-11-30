
from dataclasses import dataclass

from Model.user_model import User, user_cursor


# ============================================================
# USER PREFERENCE CONFIGURATION
# ============================================================

CONTACT_OPTIONS = (
    "Email",
    "Phone",
    "SMS",
    "None"
)

THEME_OPTIONS = (
    "Default",
    "Light",
    "Dark"
)

DEFAULT_PREFERENCES = {
    "preferred_contact": "Email",
    "email_notifications": False,
    "sms_notifications": False,
    "event_notifications": False,
    "in_app_notifications": True,
    "theme": "Default",
    "default_page": "events",
    "admin_view_enabled": False
}

PREFERENCE_COLUMNS = """
    up.id,
    up.user_id,
    up.preferred_contact,
    up.email_notifications,
    up.sms_notifications,
    up.event_notifications,
    up.in_app_notifications,
    up.theme,
    up.default_page,
    up.admin_view_enabled,
    up.updated_at
"""


# ============================================================
# USER PREFERENCES MODEL
# ============================================================

@dataclass
class UserPreferences:

    user_id: int

    preferred_contact: str = "Email"

    email_notifications: bool = False
    sms_notifications: bool = False
    event_notifications: bool = False
    in_app_notifications: bool = True

    theme: str = "Default"
    default_page: str = "events"

    admin_view_enabled: bool = False

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_preferences_id(preferences_id):

        if (
            type(preferences_id) is not int
            or preferences_id <= 0
        ):

            raise ValueError(
                "Invalid preferences ID."
            )

        return preferences_id

    @staticmethod
    def validate_preferred_contact(preferred_contact):

        if not isinstance(preferred_contact, str):

            raise ValueError(
                "Preferred contact must be a string."
            )

        preferred_contact = preferred_contact.strip()

        if preferred_contact not in CONTACT_OPTIONS:

            raise ValueError(
                "Invalid preferred contact method."
            )

        return preferred_contact

    @staticmethod
    def validate_boolean(value, field_name):

        if isinstance(value, bool):
            return value

        if type(value) is int and value in (0, 1):
            return bool(value)

        raise ValueError(
            f"{field_name} must be True or False."
        )

    @staticmethod
    def validate_theme(theme):

        if not isinstance(theme, str):

            raise ValueError(
                "Theme must be a string."
            )

        theme = theme.strip()

        if theme not in THEME_OPTIONS:

            raise ValueError(
                "Invalid theme selection."
            )

        return theme

    @staticmethod
    def validate_default_page(default_page):

        if not isinstance(default_page, str):

            raise ValueError(
                "Default page must be a string."
            )

        default_page = default_page.strip()

        if not default_page or len(default_page) > 100:

            raise ValueError(
                "Invalid default page length."
            )

        allowed_characters = (
            "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789_.-"
        )

        if (
            default_page in (".", "..")
            or any(
                character not in allowed_characters
                for character in default_page
            )
        ):

            raise ValueError(
                "Default page contains invalid characters."
            )

        return default_page

    def validate(self):

        User.validate_user_id(self.user_id)

        self.preferred_contact = (
            self.validate_preferred_contact(
                self.preferred_contact
            )
        )

        self.email_notifications = (
            self.validate_boolean(
                self.email_notifications,
                "Email notifications"
            )
        )

        self.sms_notifications = (
            self.validate_boolean(
                self.sms_notifications,
                "SMS notifications"
            )
        )

        self.event_notifications = (
            self.validate_boolean(
                self.event_notifications,
                "Event notifications"
            )
        )

        self.in_app_notifications = (
            self.validate_boolean(
                self.in_app_notifications,
                "In-app notifications"
            )
        )

        self.theme = self.validate_theme(
            self.theme
        )

        self.default_page = self.validate_default_page(
            self.default_page
        )

        self.admin_view_enabled = (
            self.validate_boolean(
                self.admin_view_enabled,
                "Administrative view"
            )
        )

    # ========================================================
    # TRANSACTION AND ROW LOCKING
    # ========================================================

    @staticmethod
    def _lock_user(cursor, user_id):
        """
        Lock the account before modifying preferences.

        Account-level locking coordinates preference changes
        with email changes, phone changes and role management.
        """

        cursor.execute("""
            SELECT
                account_status,
                email,
                email_verified_at
            FROM users
            WHERE id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    @staticmethod
    def _lock_profile(cursor, user_id):
        """
        Retrieve and lock the user's contact profile.
        """

        cursor.execute("""
            SELECT
                phone,
                phone_verified_at
            FROM user_profiles
            WHERE user_id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    @staticmethod
    def _lock_preferences(cursor, user_id):
        """
        Lock the preferences record after locking the
        associated account and profile.
        """

        cursor.execute("""
            SELECT id
            FROM user_preferences
            WHERE user_id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    # ========================================================
    # CREATE USER PREFERENCES
    # ========================================================

    def save(self, connection=None):
        """
        Create preferences for a newly registered account.

        External notifications and administrative view
        must be enabled through their dedicated methods.
        """

        if self.id is not None:

            raise ValueError(
                "These user preferences already exist."
            )

        self.validate()

        if self.email_notifications:

            raise ValueError(
                "Email notifications must be enabled "
                "after email verification."
            )

        if self.sms_notifications:

            raise ValueError(
                "SMS notifications must be enabled "
                "after phone verification."
            )

        if self.admin_view_enabled:

            raise PermissionError(
                "Administrative view must be enabled "
                "through its dedicated method."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            user = self._lock_user(
                cursor,
                self.user_id
            )

            if user is None:

                raise ValueError(
                    "User account not found."
                )

            profile = self._lock_profile(
                cursor,
                self.user_id
            )

            if profile is None:

                raise ValueError(
                    "User profile must exist before "
                    "creating preferences."
                )

            existing_preferences = (
                self._lock_preferences(
                    cursor,
                    self.user_id
                )
            )

            if existing_preferences is not None:

                raise ValueError(
                    "This user already has preferences."
                )

            cursor.execute("""
                INSERT INTO user_preferences (
                    user_id,
                    preferred_contact,
                    email_notifications,
                    sms_notifications,
                    event_notifications,
                    in_app_notifications,
                    theme,
                    default_page,
                    admin_view_enabled
                )
                VALUES (
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s
                )
            """, (
                self.user_id,
                self.preferred_contact,
                self.email_notifications,
                self.sms_notifications,
                self.event_notifications,
                self.in_app_notifications,
                self.theme,
                self.default_page,
                self.admin_view_enabled
            ))

            preferences_id = cursor.lastrowid

        self.id = preferences_id

        return self.id

    @staticmethod
    def create_defaults(
        user_id,
        connection=None
    ):
        """
        Create the standard preferences for a new user.

        Existing preferences are never overwritten.
        """

        User.validate_user_id(user_id)

        preferences = UserPreferences(
            user_id=user_id,
            **DEFAULT_PREFERENCES
        )

        preferences.save(
            connection=connection
        )

        return preferences

    # ========================================================
    # RETRIEVE USER PREFERENCES
    # ========================================================

    @staticmethod
    def get_by_id(
        preferences_id,
        connection=None
    ):

        UserPreferences.validate_preferences_id(
            preferences_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PREFERENCE_COLUMNS}
                FROM user_preferences up
                WHERE up.id = %s
            """, (
                preferences_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_by_user_id(
        user_id,
        connection=None,
        for_update=False
    ):

        User.validate_user_id(user_id)

        if for_update and (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Row locking requires an active "
                "shared transaction."
            )

        query = f"""
            SELECT {PREFERENCE_COLUMNS}
            FROM user_preferences up
            WHERE up.user_id = %s
        """

        if for_update:
            query += " FOR UPDATE"

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            if for_update:

                user = UserPreferences._lock_user(
                    cursor,
                    user_id
                )

                if user is None:
                    return None

                UserPreferences._lock_profile(
                    cursor,
                    user_id
                )

            cursor.execute(
                query,
                (user_id,)
            )

            return cursor.fetchone()

    @staticmethod
    def exists(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1
                    FROM user_preferences
                    WHERE user_id = %s
                )
            """, (
                user_id,
            ))

            return bool(cursor.fetchone()[0])

    # ========================================================
    # INTERNAL PREFERENCE UPDATE SUPPORT
    # ========================================================

    @staticmethod
    def _write_fields(
        cursor,
        user_id,
        fields
    ):
        """
        Write validated preference fields using an existing
        transaction and previously acquired row locks.

        Only trusted model methods may call this helper.
        """

        allowed_fields = {
            "preferred_contact",
            "email_notifications",
            "sms_notifications",
            "event_notifications",
            "in_app_notifications",
            "theme",
            "default_page",
            "admin_view_enabled"
        }

        if not fields:

            raise ValueError(
                "No preference fields were supplied."
            )

        if not set(fields).issubset(allowed_fields):

            raise ValueError(
                "Invalid preference update field."
            )

        assignments = ", ".join(
            f"`{field}` = %s"
            for field in fields
        )

        parameters = (
            *fields.values(),
            user_id
        )

        cursor.execute(f"""
            UPDATE user_preferences
            SET {assignments}
            WHERE user_id = %s
        """, parameters)

        return True

    @staticmethod
    def _update_fields(
        user_id,
        fields,
        connection=None
    ):
        """
        Update ordinary preferences.

        Notification subscriptions and administrative view
        are excluded from this general update method.
        """

        User.validate_user_id(user_id)

        allowed_fields = {
            "preferred_contact",
            "theme",
            "default_page"
        }

        if (
            not fields
            or not set(fields).issubset(allowed_fields)
        ):

            raise ValueError(
                "Invalid general preference update."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            user = UserPreferences._lock_user(
                cursor,
                user_id
            )

            if user is None:
                return False

            UserPreferences._lock_profile(
                cursor,
                user_id
            )

            preferences = (
                UserPreferences._lock_preferences(
                    cursor,
                    user_id
                )
            )

            if preferences is None:
                return False

            return UserPreferences._write_fields(
                cursor,
                user_id,
                fields
            )

    # ========================================================
    # UPDATE GENERAL PREFERENCES
    # ========================================================

    def update(self, connection=None):
        """
        Update ordinary account preferences.

        Notification subscriptions and administrative view
        are intentionally excluded to prevent stale objects
        from restoring outdated security-sensitive settings.
        """

        self.validate_preferences_id(self.id)

        User.validate_user_id(self.user_id)

        self.preferred_contact = (
            self.validate_preferred_contact(
                self.preferred_contact
            )
        )

        self.theme = self.validate_theme(
            self.theme
        )

        self.default_page = self.validate_default_page(
            self.default_page
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            user = self._lock_user(
                cursor,
                self.user_id
            )

            if user is None:

                raise ValueError(
                    "User account not found."
                )

            self._lock_profile(
                cursor,
                self.user_id
            )

            preferences = self._lock_preferences(
                cursor,
                self.user_id
            )

            if preferences is None:

                raise ValueError(
                    "User preferences not found."
                )

            if preferences[0] != self.id:

                raise ValueError(
                    "Preference ownership mismatch."
                )

            return self._write_fields(
                cursor,
                self.user_id,
                {
                    "preferred_contact": self.preferred_contact,
                    "theme": self.theme,
                    "default_page": self.default_page
                }
            )

    # ========================================================
    # PREFERRED CONTACT MANAGEMENT
    # ========================================================

    @staticmethod
    def update_preferred_contact(
        user_id,
        preferred_contact,
        connection=None
    ):

        preferred_contact = (
            UserPreferences.validate_preferred_contact(
                preferred_contact
            )
        )

        return UserPreferences._update_fields(
            user_id,
            {
                "preferred_contact": preferred_contact
            },
            connection=connection
        )

    # ========================================================
    # NOTIFICATION PREFERENCE MANAGEMENT
    # ========================================================

    @staticmethod
    def update_notification_preferences(
        user_id,
        email_notifications=None,
        sms_notifications=None,
        event_notifications=None,
        in_app_notifications=None,
        connection=None
    ):
        """
        Update explicitly supplied notification preferences.

        None means the existing preference is unchanged.

        External notifications require verified contact
        information and an active user account.

        Disabling external or event notifications cancels
        outstanding deliveries within the same transaction.
        """

        from Model.notification_model import Notification

        User.validate_user_id(user_id)

        requested_preferences = {
            "email_notifications": email_notifications,
            "sms_notifications": sms_notifications,
            "event_notifications": event_notifications,
            "in_app_notifications": in_app_notifications
        }

        fields = {}

        for field, value in requested_preferences.items():

            if value is not None:

                fields[field] = (
                    UserPreferences.validate_boolean(
                        value,
                        field
                    )
                )

        if not fields:

            raise ValueError(
                "No notification preferences were supplied."
            )

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, active_connection):

            user = UserPreferences._lock_user(
                cursor,
                user_id
            )

            if user is None:
                return False

            account_status = user[0]
            email = user[1]
            email_verified_at = user[2]

            profile = UserPreferences._lock_profile(
                cursor,
                user_id
            )

            preferences = (
                UserPreferences._lock_preferences(
                    cursor,
                    user_id
                )
            )

            if preferences is None:
                return False

            # --------------------------------------------
            # Email notification eligibility
            # --------------------------------------------

            if fields.get("email_notifications") is True:

                if account_status != "Active":

                    raise PermissionError(
                        "An active account is required "
                        "to enable email notifications."
                    )

                if (
                    not email
                    or email_verified_at is None
                ):

                    raise ValueError(
                        "Verify your email address before "
                        "enabling email notifications."
                    )

            # --------------------------------------------
            # SMS notification eligibility
            # --------------------------------------------

            if fields.get("sms_notifications") is True:

                if account_status != "Active":

                    raise PermissionError(
                        "An active account is required "
                        "to enable SMS notifications."
                    )

                if profile is None:

                    raise ValueError(
                        "A user profile is required "
                        "to enable SMS notifications."
                    )

                phone = profile[0]
                phone_verified_at = profile[1]

                if (
                    not phone
                    or not phone.strip()
                    or phone_verified_at is None
                ):

                    raise ValueError(
                        "Verify your phone number before "
                        "enabling SMS notifications."
                    )

            UserPreferences._write_fields(
                cursor,
                user_id,
                fields
            )

            # --------------------------------------------
            # Cancel outstanding external deliveries
            # --------------------------------------------

            if fields.get("email_notifications") is False:

                Notification.cancel_user_deliveries(
                    user_id=user_id,
                    connection=active_connection,
                    channel="Email",
                    error_code="PreferenceDisabled"
                )

            if fields.get("sms_notifications") is False:

                Notification.cancel_user_deliveries(
                    user_id=user_id,
                    connection=active_connection,
                    channel="SMS",
                    error_code="PreferenceDisabled"
                )

            if fields.get("event_notifications") is False:

                Notification.cancel_user_deliveries(
                    user_id=user_id,
                    connection=active_connection,
                    event_only=True,
                    error_code="EventSubscriptionDisabled"
                )

            return True


    # ========================================================
    # EMAIL NOTIFICATION MANAGEMENT
    # ========================================================

    @staticmethod
    def update_email_notifications(
        user_id,
        enabled,
        connection=None
    ):

        enabled = UserPreferences.validate_boolean(
            enabled,
            "Email notifications"
        )

        return (
            UserPreferences.update_notification_preferences(
                user_id,
                email_notifications=enabled,
                connection=connection
            )
        )

    # ========================================================
    # SMS NOTIFICATION MANAGEMENT
    # ========================================================

    @staticmethod
    def update_sms_notifications(
        user_id,
        enabled,
        connection=None
    ):

        enabled = UserPreferences.validate_boolean(
            enabled,
            "SMS notifications"
        )

        return (
            UserPreferences.update_notification_preferences(
                user_id,
                sms_notifications=enabled,
                connection=connection
            )
        )

    # ========================================================
    # EVENT NOTIFICATION MANAGEMENT
    # ========================================================

    @staticmethod
    def update_event_notifications(
        user_id,
        enabled,
        connection=None
    ):

        enabled = UserPreferences.validate_boolean(
            enabled,
            "Event notifications"
        )

        return (
            UserPreferences.update_notification_preferences(
                user_id,
                event_notifications=enabled,
                connection=connection
            )
        )

    # ========================================================
    # IN-APP NOTIFICATION MANAGEMENT
    # ========================================================

    @staticmethod
    def update_in_app_notifications(
        user_id,
        enabled,
        connection=None
    ):

        enabled = UserPreferences.validate_boolean(
            enabled,
            "In-app notifications"
        )

        return (
            UserPreferences.update_notification_preferences(
                user_id,
                in_app_notifications=enabled,
                connection=connection
            )
        )

    # ========================================================
    # THEME MANAGEMENT
    # ========================================================

    @staticmethod
    def update_theme(
        user_id,
        theme,
        connection=None
    ):

        theme = UserPreferences.validate_theme(
            theme
        )

        return UserPreferences._update_fields(
            user_id,
            {
                "theme": theme
            },
            connection=connection
        )

    # ========================================================
    # DEFAULT PAGE MANAGEMENT
    # ========================================================

    @staticmethod
    def update_default_page(
        user_id,
        default_page,
        connection=None
    ):
        """
        Store an internal page identifier.

        The Logic layer must verify that the page exists
        and that the user has permission to access it.
        """

        default_page = (
            UserPreferences.validate_default_page(
                default_page
            )
        )

        return UserPreferences._update_fields(
            user_id,
            {
                "default_page": default_page
            },
            connection=connection
        )

    # ========================================================
    # ADMINISTRATIVE VIEW MANAGEMENT
    # ========================================================

    @staticmethod
    def update_admin_view(
        user_id,
        admin_view_enabled,
        connection
    ):
        """
        Enable or disable the administrative interface.

        This preference never grants administrative
        permissions or authorization roles.
        """

        User.validate_user_id(user_id)

        admin_view_enabled = (
            UserPreferences.validate_boolean(
                admin_view_enabled,
                "Administrative view"
            )
        )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Administrative view changes require "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            user = UserPreferences._lock_user(
                cursor,
                user_id
            )

            if user is None:
                return False

            if admin_view_enabled:

                if user[0] != "Active":

                    raise PermissionError(
                        "An active account is required "
                        "to enable administrative view."
                    )

                cursor.execute("""
                    SELECT ur.role_id
                    FROM user_roles ur
                    JOIN roles r
                      ON r.id = ur.role_id
                    WHERE ur.user_id = %s
                      AND r.name = 'Admin'
                    FOR UPDATE
                """, (
                    user_id,
                ))

                if cursor.fetchone() is None:

                    raise PermissionError(
                        "Only administrators can enable "
                        "administrative view."
                    )

            UserPreferences._lock_profile(
                cursor,
                user_id
            )

            preferences = (
                UserPreferences._lock_preferences(
                    cursor,
                    user_id
                )
            )

            if preferences is None:
                return False

            return UserPreferences._write_fields(
                cursor,
                user_id,
                {
                    "admin_view_enabled": admin_view_enabled
                }
            )


# ============================================================
# END OF USER PREFERENCES MODEL
# ============================================================