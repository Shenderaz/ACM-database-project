from dataclasses import dataclass
from datetime import date, datetime

from Model.user_model import User, user_cursor


# ============================================================
# USER PROFILE CONFIGURATION
# ============================================================

PROFILE_COLUMNS = """
    up.id,
    up.user_id,
    up.first_name,
    up.last_name,
    up.phone,
    up.phone_verified_at,
    up.date_of_birth,
    up.gender,
    up.volunteer_interest,
    up.created_at,
    up.updated_at
"""
GENDER_OPTIONS = (
    "Male",
    "Female",
    "Non-binary",
    "Prefer not to say"
)

# ============================================================
# USER PROFILE MODEL
# ============================================================

@dataclass
class UserProfile:

    user_id: int

    first_name: str
    last_name: str

    phone: str | None = None
    date_of_birth: date | None = None
    gender: str | None = None

    volunteer_interest: bool = False

    id: int | None = None

    # ========================================================
    # PROFILE VALIDATION
    # ========================================================

    @staticmethod
    def validate_name(value, field_name):

        if not isinstance(value, str):

            raise ValueError(
                f"{field_name} must be a string."
            )

        value = value.strip()

        if not value:

            raise ValueError(
                f"{field_name} is required."
            )

        if len(value) > 100:

            raise ValueError(
                f"{field_name} cannot exceed "
                "100 characters."
            )

        if any(
            ord(character) < 32
            or ord(character) == 127
            for character in value
        ):

            raise ValueError(
                f"{field_name} contains invalid characters."
            )

        return value

    @staticmethod
    def validate_phone(phone):

        if phone is None:
            return None

        if not isinstance(phone, str):

            raise ValueError(
                "Phone number must be a string."
            )

        phone = phone.strip()

        if not phone:
            return None

        if len(phone) > 30:

            raise ValueError(
                "Phone number cannot exceed "
                "30 characters."
            )

        allowed_characters = (
            "0123456789+()- ."
        )

        if any(
            character not in allowed_characters
            for character in phone
        ):

            raise ValueError(
                "Phone number contains invalid characters."
            )

        normalized_phone = "".join(
            character
            for character in phone
            if character not in "()- ."
        )

        # ----------------------------------------
        # International phone numbers
        # ----------------------------------------

        if normalized_phone.startswith("+"):

            digits = normalized_phone[1:]

        # ----------------------------------------
        # Domestic phone numbers
        # ----------------------------------------

        elif len(normalized_phone) == 10:

            digits = "1" + normalized_phone

        elif (
            len(normalized_phone) == 11
            and normalized_phone.startswith("1")
        ):

            digits = normalized_phone

        else:

            raise ValueError(
                "Enter a valid phone number or include "
                "the international country code."
            )

        # ----------------------------------------
        # Validate normalized phone number
        # ----------------------------------------

        if (
            not digits
            or any(
                character not in "0123456789"
                for character in digits
            )
            or not 7 <= len(digits) <= 15
            or digits.startswith("0")
        ):

            raise ValueError(
                "Invalid international phone number."
            )

        if digits.startswith("1") and len(digits) != 11:

            raise ValueError(
                "Invalid North American phone number."
            )

        return "+" + digits

    @staticmethod
    def validate_date_of_birth(date_of_birth):

        if date_of_birth is None:
            return None

        if isinstance(date_of_birth, str):

            date_of_birth = date_of_birth.strip()

            if not date_of_birth:
                return None

            try:

                date_of_birth = date.fromisoformat(
                    date_of_birth
                )

            except ValueError as error:

                raise ValueError(
                    "Date of birth must be a valid "
                    "date in YYYY-MM-DD format."
                ) from error

        if (
            not isinstance(date_of_birth, date)
            or isinstance(date_of_birth, datetime)
        ):

            raise ValueError(
                "Invalid date of birth."
            )

        if date_of_birth > date.today():

            raise ValueError(
                "Date of birth cannot be in the future."
            )

        if date_of_birth.year < 1000:

            raise ValueError(
                "Date of birth is outside the "
                "supported database date range."
            )

        return date_of_birth

    @staticmethod
    def validate_gender(gender):

        if gender is None:
            return None

        if not isinstance(gender, str):

            raise ValueError(
                "Gender must be a string."
            )

        gender = gender.strip()

        if not gender:
            return None

        if gender not in GENDER_OPTIONS:

            raise ValueError(
                "Invalid gender option. "
                "Gender must be Male, Female, "
                "Non-binary, or Prefer not to say."
            )

        return gender

    @staticmethod
    def validate_volunteer_interest(volunteer_interest):

        if type(volunteer_interest) is bool:

            return volunteer_interest

        if (
            type(volunteer_interest) is int
            and volunteer_interest in (0, 1)
        ):

            return bool(volunteer_interest)

        raise ValueError(
            "Volunteer interest must be a boolean."
        )

    def validate(self):
        """
        Validate and normalize all profile information.
        """

        self.user_id = User.validate_user_id(
            self.user_id
        )

        self.first_name = self.validate_name(
            self.first_name,
            "First name"
        )

        self.last_name = self.validate_name(
            self.last_name,
            "Last name"
        )

        self.phone = self.validate_phone(
            self.phone
        )

        self.date_of_birth = self.validate_date_of_birth(
            self.date_of_birth
        )

        self.gender = self.validate_gender(
            self.gender
        )

        self.volunteer_interest = (
            self.validate_volunteer_interest(
                self.volunteer_interest
            )
        )

    # ========================================================
    # CREATE USER PROFILE
    # ========================================================

    def save(self, connection=None):
        """
        Create a profile for an existing user account.

        During registration, the account and profile must
        be created within the same shared transaction.
        """

        if self.id is not None:

            raise ValueError(
                "This profile already exists."
            )

        self.validate()

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                INSERT INTO user_profiles (
                    user_id,
                    first_name,
                    last_name,
                    phone,
                    phone_verified_at,
                    date_of_birth,
                    gender,
                    volunteer_interest
                )
                VALUES (
                    %s, %s, %s, %s, NULL, %s, %s, %s
                )
            """, (
                self.user_id,
                self.first_name,
                self.last_name,
                self.phone,
                self.date_of_birth,
                self.gender,
                self.volunteer_interest
            ))

            profile_id = cursor.lastrowid

        self.id = profile_id

        return self.id

    # ========================================================
    # RETRIEVE USER PROFILES
    # ========================================================

    @staticmethod
    def get_by_id(
        profile_id,
        connection=None
    ):

        if type(profile_id) is not int or profile_id <= 0:

            raise ValueError(
                "Invalid profile ID."
            )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PROFILE_COLUMNS}
                FROM user_profiles up
                WHERE up.id = %s
            """, (
                profile_id,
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
                "Profile row locking requires "
                "an active shared transaction."
            )

        query = f"""
            SELECT {PROFILE_COLUMNS}
            FROM user_profiles up
            WHERE up.user_id = %s
        """

        if for_update:

            query += " FOR UPDATE"

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(
                query,
                (user_id,)
            )

            return cursor.fetchone()

    # ========================================================
    # PROFILE EXISTENCE CHECK
    # ========================================================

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
                    FROM user_profiles
                    WHERE user_id = %s
                )
            """, (
                user_id,
            ))

            return bool(
                cursor.fetchone()[0]
            )

    # ========================================================
    # SEARCH AND FILTER USER PROFILES
    # ========================================================

    @staticmethod
    def _build_search_filters(
        search="",
        volunteer_interest=None,
        account_status=None
    ):

        conditions = []
        parameters = []

        if not isinstance(search, str):

            raise ValueError(
                "Search must be a string."
            )

        search = search.strip()

        if len(search) > 255:

            raise ValueError(
                "Search value is too long."
            )

        if search:

            search_value = f"%{search}%"

            conditions.append("""
                (
                    up.first_name LIKE %s
                    OR up.last_name LIKE %s
                    OR CONCAT_WS(
                        ' ',
                        up.first_name,
                        up.last_name
                    ) LIKE %s
                    OR u.username LIKE %s
                    OR u.email LIKE %s
                )
            """)

            parameters.extend(
                [search_value] * 5
            )

        if volunteer_interest is not None:

            volunteer_interest = (
                UserProfile.validate_volunteer_interest(
                    volunteer_interest
                )
            )

            conditions.append(
                "up.volunteer_interest = %s"
            )

            parameters.append(
                volunteer_interest
            )

        if account_status is not None:

            User.validate_account_status(
                account_status
            )

            conditions.append(
                "u.account_status = %s"
            )

            parameters.append(
                account_status
            )

        where_clause = ""

        if conditions:

            where_clause = (
                " WHERE "
                + " AND ".join(conditions)
            )

        return where_clause, parameters

    @staticmethod
    def get_all(
        search="",
        volunteer_interest=None,
        account_status=None,
        sort="name",
        limit=100,
        offset=0,
        connection=None
    ):
        """
        Retrieve profiles for authorized administrative use.

        The Logic layer must verify access permissions
        before exposing any profile information.
        """

        if type(limit) is not int or not 1 <= limit <= 500:

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        sort_options = {
            "name": (
                "up.last_name ASC, "
                "up.first_name ASC, up.id ASC"
            ),
            "newest": (
                "up.created_at DESC, up.id DESC"
            ),
            "oldest": (
                "up.created_at ASC, up.id ASC"
            ),
            "updated": (
                "up.updated_at DESC, up.id DESC"
            ),
            "username": (
                "u.username ASC, up.id ASC"
            )
        }

        if not isinstance(sort, str):

            raise ValueError(
                "Invalid sort option."
            )

        order_by = sort_options.get(
            sort,
            sort_options["name"]
        )

        where_clause, parameters = (
            UserProfile._build_search_filters(
                search,
                volunteer_interest,
                account_status
            )
        )

        parameters.extend(
            [limit, offset]
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    up.id,
                    up.user_id,
                    up.first_name,
                    up.last_name,
                    up.volunteer_interest,
                    up.created_at,
                    up.updated_at,
                    u.username,
                    u.email,
                    u.account_status
                FROM user_profiles up
                JOIN users u
                  ON u.id = up.user_id
                {where_clause}
                ORDER BY {order_by}
                LIMIT %s OFFSET %s
            """, (
                tuple(parameters)
            ))

            return cursor.fetchall()

    @staticmethod
    def count(
        search="",
        volunteer_interest=None,
        account_status=None,
        connection=None
    ):

        where_clause, parameters = (
            UserProfile._build_search_filters(
                search,
                volunteer_interest,
                account_status
            )
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM user_profiles up
                JOIN users u
                  ON u.id = up.user_id
                {where_clause}
            """, (
                tuple(parameters)
            ))

            return cursor.fetchone()[0]

    # ========================================================
    # UPDATE USER PROFILE
    # ========================================================

    def update(self, connection=None):
        """
        Update an existing user profile.

        Profile ownership cannot be changed through
        this method.

        Changing or removing a phone number invalidates
        phone verification, disables SMS notifications and
        cancels outstanding SMS deliveries.
        """

        if type(self.id) is not int or self.id <= 0:

            raise ValueError(
                "Invalid profile ID."
            )

        from Model.notification_model import Notification

        self.validate()

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, active_connection):

            # ----------------------------------------
            # Lock the user account
            # ----------------------------------------

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                self.user_id,
            ))

            if cursor.fetchone() is None:

                raise ValueError(
                    "User account not found."
                )

            # ----------------------------------------
            # Lock the existing profile
            # ----------------------------------------

            cursor.execute("""
                SELECT
                    user_id,
                    phone
                FROM user_profiles
                WHERE id = %s
                FOR UPDATE
            """, (
                self.id,
            ))

            existing_profile = cursor.fetchone()

            if existing_profile is None:

                raise ValueError(
                    "User profile not found."
                )

            if existing_profile[0] != self.user_id:

                raise ValueError(
                    "Profile ownership cannot be changed."
                )

            # ----------------------------------------
            # Detect phone number changes
            # ----------------------------------------

            existing_phone = existing_profile[1]

            phone_changed = (
                existing_phone != self.phone
            )

            # ----------------------------------------
            # Update profile information
            # ----------------------------------------

            cursor.execute("""
                UPDATE user_profiles
                SET
                    first_name = %s,
                    last_name = %s,
                    phone = %s,
                    phone_verified_at = CASE
                        WHEN %s = TRUE THEN NULL
                        ELSE phone_verified_at
                    END,
                    date_of_birth = %s,
                    gender = %s,
                    volunteer_interest = %s
                WHERE id = %s
                  AND user_id = %s
            """, (
                self.first_name,
                self.last_name,
                self.phone,
                phone_changed,
                self.date_of_birth,
                self.gender,
                self.volunteer_interest,
                self.id,
                self.user_id
            ))

            # ----------------------------------------
            # Disable SMS notifications when the
            # phone number changes
            # ----------------------------------------

            if phone_changed:

                cursor.execute("""
                    UPDATE user_preferences
                    SET sms_notifications = FALSE
                    WHERE user_id = %s
                """, (
                    self.user_id,
                ))

                Notification.cancel_user_deliveries(
                    user_id=self.user_id,
                    connection=active_connection,
                    channel="SMS",
                    error_code="ContactChanged"
                )

        return True

    # ========================================================
    # PHONE VERIFICATION MANAGEMENT
    # ========================================================

    @staticmethod
    def verify_phone(
        user_id,
        expected_phone,
        connection
    ):
        """
        Mark a phone number as verified.

        This method must only be called after successful
        phone ownership verification by the Logic layer.

        Verification does not automatically enable
        SMS notifications.
        """

        User.validate_user_id(user_id)

        expected_phone = UserProfile.validate_phone(
            expected_phone
        )

        if expected_phone is None:

            raise ValueError(
                "A phone number is required."
            )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Phone verification requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            # ----------------------------------------
            # Lock the user account
            # ----------------------------------------

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                  AND account_status = 'Active'
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:

                return False

            # ----------------------------------------
            # Verify the expected phone number
            # ----------------------------------------

            cursor.execute("""
                UPDATE user_profiles
                SET phone_verified_at = UTC_TIMESTAMP()
                WHERE user_id = %s
                  AND BINARY phone = BINARY %s
                  AND phone_verified_at IS NULL
            """, (
                user_id,
                expected_phone
            ))

            return cursor.rowcount == 1

    @staticmethod
    def is_phone_verified(
        user_id,
        connection=None
    ):
        """
        Determine whether the user's current phone
        number has been verified.
        """

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1
                    FROM user_profiles
                    WHERE user_id = %s
                      AND phone IS NOT NULL
                      AND TRIM(phone) <> ''
                      AND phone_verified_at IS NOT NULL
                )
            """, (
                user_id,
            ))

            return bool(
                cursor.fetchone()[0]
            )

    @staticmethod
    def revoke_phone_verification(
        user_id,
        connection
    ):
        """
        Revoke phone verification and disable SMS
        notifications without removing the phone number.
        Cancel outstanding SMS deliveries in the same
        transaction.

        The Logic layer must authorize this operation.
        """

        from Model.notification_model import Notification

        User.validate_user_id(user_id)

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Revoking phone verification requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            # ----------------------------------------
            # Lock the user account
            # ----------------------------------------

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:

                return False

            # ----------------------------------------
            # Lock the user profile
            # ----------------------------------------

            cursor.execute("""
                SELECT id
                FROM user_profiles
                WHERE user_id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:

                return False

            # ----------------------------------------
            # Revoke verification
            # ----------------------------------------

            cursor.execute("""
                UPDATE user_profiles
                SET phone_verified_at = NULL
                WHERE user_id = %s
            """, (
                user_id,
            ))

            # ----------------------------------------
            # Disable SMS notifications
            # ----------------------------------------

            cursor.execute("""
                UPDATE user_preferences
                SET sms_notifications = FALSE
                WHERE user_id = %s
            """, (
                user_id,
            ))

            Notification.cancel_user_deliveries(
                user_id=user_id,
                connection=connection,
                channel="SMS",
                error_code="RecipientIneligible"
            )

        return True

    # ========================================================
    # VOLUNTEER INTEREST MANAGEMENT
    # ========================================================

    @staticmethod
    def update_volunteer_interest(
        user_id,
        volunteer_interest,
        connection=None
    ):
        """
        Update a user's interest in volunteering.

        This does not create an application, assign a
        role or grant authorization permissions.
        """

        User.validate_user_id(user_id)

        volunteer_interest = (
            UserProfile.validate_volunteer_interest(
                volunteer_interest
            )
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                SELECT id
                FROM user_profiles
                WHERE user_id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:

                return False

            cursor.execute("""
                UPDATE user_profiles
                SET volunteer_interest = %s
                WHERE user_id = %s
            """, (
                volunteer_interest,
                user_id
            ))

        return True

    # ========================================================
    # FULL NAME RETRIEVAL
    # ========================================================

    @staticmethod
    def get_full_name(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT CONCAT_WS(
                    ' ',
                    first_name,
                    last_name
                )
                FROM user_profiles
                WHERE user_id = %s
            """, (
                user_id,
            ))

            record = cursor.fetchone()

            return record[0] if record else None


# ============================================================
# END OF USER PROFILE MODEL
# ============================================================