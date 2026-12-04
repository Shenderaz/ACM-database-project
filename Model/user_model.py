from contextlib import contextmanager
from dataclasses import dataclass, field

from Database.database import get_connection


# ============================================================
# USER ACCOUNT CONFIGURATION
# ============================================================

ACCOUNT_STATUSES = (
    "Pending",
    "Active",
    "Suspended",
    "Rejected",
    "Disabled"
)

SELF_SERVICE_ROLES = (
    "Attendee",
    "Donor"
)

USER_COLUMNS = """
    u.id,
    u.username,
    u.email,
    u.account_status,
    u.email_verified_at,
    u.created_at,
    u.updated_at,
    u.last_login,
    u.approved_by,
    u.approved_at,
    u.session_version
"""


# ============================================================
# DATABASE TRANSACTION SUPPORT
# ============================================================

@contextmanager
def user_cursor(
    connection=None,
    dictionary=False,
    write=False,
    include_connection=False
):
    """
    Provide a database cursor for user operations.

    Independent operations manage their own transactions.

    Shared transactions are managed by the calling Logic
    function so multiple model operations can be committed
    or rolled back together.
    """

    owns_connection = connection is None

    conn = (
        get_connection()
        if owns_connection
        else connection
    )

    cursor = None

    try:

        if (
            write
            and not owns_connection
            and not conn.in_transaction
        ):

            raise RuntimeError(
                "A shared write requires an active transaction."
            )

        cursor = conn.cursor(
            dictionary=dictionary,
            buffered=True
        )

        if include_connection:
            yield cursor, conn
        else:
            yield cursor

        if owns_connection and write:
            conn.commit()

    except Exception:

        if owns_connection:
            conn.rollback()

        raise

    finally:

        try:

            if cursor is not None:
                cursor.close()

        finally:

            if owns_connection:
                conn.close()


# ============================================================
# USER ACCOUNT MODEL
# ============================================================

@dataclass
class User:

    username: str
    email: str

    password_hash: str = field(
        repr=False
    )

    account_status: str = "Pending"

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_user_id(user_id):

        if (
            type(user_id) is not int
            or not 1 <= user_id <= 2147483647
        ):

            raise ValueError(
                "Invalid user ID."
            )

        return user_id

    @staticmethod
    def validate_username(username):

        if not isinstance(username, str):

            raise ValueError(
                "Username must be a string."
            )

        username = username.strip()

        if not 3 <= len(username) <= 100:

            raise ValueError(
                "Username must contain between "
                "3 and 100 characters."
            )

        allowed_characters = (
            "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789_.-"
        )

        if any(
            character not in allowed_characters
            for character in username
        ):

            raise ValueError(
                "Username contains invalid characters."
            )

        return username

    @staticmethod
    def validate_email(email):

        if not isinstance(email, str):

            raise ValueError(
                "Email must be a string."
            )

        email = email.strip().lower()

        if not email or len(email) > 255:

            raise ValueError(
                "Invalid email address length."
            )

        if (
            email.count("@") != 1
            or any(
                character.isspace()
                for character in email
            )
        ):

            raise ValueError(
                "Invalid email address."
            )

        local_part, domain = email.split("@")

        if (
            not local_part
            or not domain
            or "." not in domain
            or domain.startswith(".")
            or domain.endswith(".")
        ):

            raise ValueError(
                "Invalid email address."
            )

        return email

    @staticmethod
    def validate_password_hash(password_hash):
        """
        Accept supported Werkzeug scrypt password hashes.

        Plain-text passwords must never be passed directly
        to the User model.
        """

        if (
            not isinstance(password_hash, str)
            or not password_hash
            or len(password_hash) > 255
        ):

            raise ValueError(
                "Invalid password hash."
            )

        parts = password_hash.split("$")

        if len(parts) != 3:

            raise ValueError(
                "Invalid password hash format."
            )

        method, salt, digest = parts

        if method != "scrypt:32768:8:1":

            raise ValueError(
                "Unsupported password hashing parameters."
            )

        if not salt:

            raise ValueError(
                "Password hash salt is missing."
            )

        if (
            len(digest) != 128
            or any(
                character not in "0123456789abcdef"
                for character in digest
            )
        ):

            raise ValueError(
                "Invalid password hash digest."
            )

        return password_hash

    @staticmethod
    def validate_account_status(account_status):

        if account_status not in ACCOUNT_STATUSES:

            raise ValueError(
                "Invalid account status."
            )

        return account_status

    # ========================================================
    # CREATE USER ACCOUNT
    # ========================================================

    def save(self, connection=None):
        """
        Create a new user account.

        All accounts begin as Pending at the database level.

        Self-service accounts are activated within the same
        registration transaction before it is committed.
        """

        if self.id is not None:

            raise ValueError(
                "This user account already exists."
            )

        self.username = self.validate_username(
            self.username
        )

        self.email = self.validate_email(
            self.email
        )

        self.password_hash = self.validate_password_hash(
            self.password_hash
        )

        if self.account_status != "Pending":

            raise ValueError(
                "New accounts must initially be Pending."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                INSERT INTO users (
                    username,
                    email,
                    password_hash,
                    account_status,
                    session_version
                )
                VALUES (%s, %s, %s, 'Pending', 1)
            """, (
                self.username,
                self.email,
                self.password_hash
            ))

            user_id = cursor.lastrowid

        self.id = user_id

        return self.id

    # ========================================================
    # SELF-SERVICE ACCOUNT ACTIVATION
    # ========================================================

    @staticmethod
    def activate_self_registered_user(
        user_id,
        role_name,
        connection
    ):
        """
        Activate a newly registered Attendee or Donor.

        Role assignment and activation occur in the same
        transaction as account registration.

        This method is intended only for the trusted
        self-service registration workflow.
        """

        User.validate_user_id(user_id)

        if role_name not in SELF_SERVICE_ROLES:

            raise ValueError(
                "Only Attendee and Donor accounts "
                "support automatic activation."
            )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Self-service activation requires "
                "an active registration transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                SELECT
                    account_status,
                    approved_at,
                    approved_by
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            user = cursor.fetchone()

            if user is None:

                raise ValueError(
                    "User account not found."
                )

            if user != ("Pending", None, None):

                raise ValueError(
                    "Account is not eligible for "
                    "self-service activation."
                )

            cursor.execute("""
                SELECT COUNT(*)
                FROM user_roles
                WHERE user_id = %s
            """, (
                user_id,
            ))

            if cursor.fetchone()[0]:

                raise ValueError(
                    "User already has an authorization role."
                )

            cursor.execute("""
                SELECT COUNT(*)
                FROM account_applications
                WHERE user_id = %s
            """, (
                user_id,
            ))

            if cursor.fetchone()[0]:

                raise ValueError(
                    "Account already has an application."
                )

            cursor.execute("""
                SELECT id
                FROM roles
                WHERE name = %s
            """, (
                role_name,
            ))

            role = cursor.fetchone()

            if role is None:

                raise RuntimeError(
                    "Required self-service role not found."
                )

            cursor.execute("""
                INSERT INTO user_roles (
                    user_id,
                    role_id,
                    assigned_by
                )
                VALUES (%s, %s, NULL)
            """, (
                user_id,
                role[0]
            ))

            cursor.execute("""
                UPDATE users
                SET account_status = 'Active'
                WHERE id = %s
                  AND account_status = 'Pending'
            """, (
                user_id,
            ))

            if cursor.rowcount != 1:

                raise RuntimeError(
                    "Unable to activate self-service account."
                )

        return True

    # ========================================================
    # RETRIEVE USER ACCOUNTS
    # ========================================================

    @staticmethod
    def get_by_id(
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
            SELECT {USER_COLUMNS}
            FROM users u
            WHERE u.id = %s
        """

        if for_update:
            query += " FOR UPDATE"

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(query, (user_id,))

            return cursor.fetchone()

    @staticmethod
    def get_by_username(
        username,
        connection=None
    ):

        username = User.validate_username(username)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {USER_COLUMNS}
                FROM users u
                WHERE u.username = %s
            """, (
                username,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_by_email(
        email,
        connection=None
    ):

        email = User.validate_email(email)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {USER_COLUMNS}
                FROM users u
                WHERE u.email = %s
            """, (
                email,
            ))

            return cursor.fetchone()

    # ========================================================
    # AUTHENTICATION RETRIEVAL
    # ========================================================

    @staticmethod
    def get_for_authentication(
        identifier,
        connection=None
    ):
        """
        Retrieve credentials for authentication only.

        Never return this result directly to a View,
        API response or browser.
        """

        if not isinstance(identifier, str):
            return None

        identifier = identifier.strip()

        if not identifier or len(identifier) > 255:
            return None

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute("""
                SELECT
                    id,
                    username,
                    email,
                    password_hash,
                    account_status,
                    email_verified_at,
                    session_version
                FROM users
                WHERE username = %s
                   OR email = %s
                LIMIT 2
            """, (
                identifier,
                identifier.lower()
            ))

            records = cursor.fetchall()

            if len(records) != 1:
                return None

            return records[0]

    @staticmethod
    def get_password_hash(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT password_hash
                FROM users
                WHERE id = %s
            """, (
                user_id,
            ))

            record = cursor.fetchone()

            return record[0] if record else None

    # ========================================================
    # SEARCH AND FILTER USER ACCOUNTS
    # ========================================================

    @staticmethod
    def _build_search_filters(
        search="",
        account_status=None,
        role_name=None,
        email_verified=None
    ):

        conditions = []
        parameters = []

        # ------------------------------------------------
        # Account status filtering
        # ------------------------------------------------

        if account_status is not None:

            User.validate_account_status(
                account_status
            )

            conditions.append(
                "u.account_status = %s"
            )

            parameters.append(account_status)

        # ------------------------------------------------
        # Account search
        # ------------------------------------------------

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
                    u.username LIKE %s
                    OR u.email LIKE %s
                    OR up.first_name LIKE %s
                    OR up.last_name LIKE %s
                    OR CONCAT_WS(
                        ' ',
                        up.first_name,
                        up.last_name
                    ) LIKE %s
                )
            """)

            parameters.extend(
                [search_value] * 5
            )

        # ------------------------------------------------
        # Authorization role filtering
        # ------------------------------------------------

        if role_name is not None:

            if not isinstance(role_name, str):

                raise ValueError(
                    "Role name must be a string."
                )

            role_name = role_name.strip()

            if role_name == "Unassigned":

                conditions.append("""
                    NOT EXISTS (
                        SELECT 1
                        FROM user_roles ur
                        WHERE ur.user_id = u.id
                    )
                """)

            else:

                from Model.role_model import Role

                role_name = Role.validate_role_name(
                    role_name
                )

                conditions.append("""
                    EXISTS (
                        SELECT 1
                        FROM user_roles ur
                        JOIN roles r
                          ON r.id = ur.role_id
                        WHERE ur.user_id = u.id
                          AND r.name = %s
                    )
                """)

                parameters.append(role_name)

        # ------------------------------------------------
        # Email verification filtering
        # ------------------------------------------------

        if email_verified is not None:

            if type(email_verified) is not bool:

                raise ValueError(
                    "Email verification filter "
                    "must be a boolean."
                )

            if email_verified:

                conditions.append(
                    "u.email_verified_at IS NOT NULL"
                )

            else:

                conditions.append(
                    "u.email_verified_at IS NULL"
                )

        # ------------------------------------------------
        # Construct combined WHERE clause
        # ------------------------------------------------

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
        account_status=None,
        sort="newest",
        limit=100,
        offset=0,
        connection=None,
        *,
        role_name=None,
        email_verified=None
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
            "newest": "u.created_at DESC, u.id DESC",
            "oldest": "u.created_at ASC, u.id ASC",
            "username": "u.username ASC, u.id ASC",
            "name": (
                "up.last_name ASC, "
                "up.first_name ASC, u.id ASC"
            ),
            "status": (
                "u.account_status ASC, "
                "u.username ASC, u.id ASC"
            ),
            "last_login": "u.last_login DESC, u.id DESC"
        }

        order_by = sort_options.get(
            sort,
            sort_options["newest"]
        )

        where_clause, parameters = (
            User._build_search_filters(
                search=search,
                account_status=account_status,
                role_name=role_name,
                email_verified=email_verified
            )
        )

        query = f"""
            SELECT
                {USER_COLUMNS},
                up.first_name,
                up.last_name
            FROM users u
            LEFT JOIN user_profiles up
              ON up.user_id = u.id
            {where_clause}
            ORDER BY {order_by}
            LIMIT %s OFFSET %s
        """

        parameters.extend(
            [limit, offset]
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(
                query,
                tuple(parameters)
            )

            return cursor.fetchall()

    @staticmethod
    def count(
        search="",
        account_status=None,
        connection=None,
        *,
        role_name=None,
        email_verified=None
    ):

        where_clause, parameters = (
            User._build_search_filters(
                search=search,
                account_status=account_status,
                role_name=role_name,
                email_verified=email_verified
            )
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM users u
                LEFT JOIN user_profiles up
                  ON up.user_id = u.id
                {where_clause}
            """, (
                tuple(parameters)
            ))

            return cursor.fetchone()[0]

    # ========================================================
    # DUPLICATE ACCOUNT CHECKS
    # ========================================================

    @staticmethod
    def username_exists(
        username,
        exclude_user_id=None,
        connection=None
    ):

        username = User.validate_username(username)

        query = """
            SELECT EXISTS (
                SELECT 1
                FROM users
                WHERE username = %s
        """

        parameters = [username]

        if exclude_user_id is not None:

            User.validate_user_id(exclude_user_id)

            query += " AND id != %s"

            parameters.append(exclude_user_id)

        query += ")"

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(
                query,
                tuple(parameters)
            )

            return bool(cursor.fetchone()[0])

    @staticmethod
    def email_exists(
        email,
        exclude_user_id=None,
        connection=None
    ):

        email = User.validate_email(email)

        query = """
            SELECT EXISTS (
                SELECT 1
                FROM users
                WHERE email = %s
        """

        parameters = [email]

        if exclude_user_id is not None:

            User.validate_user_id(exclude_user_id)

            query += " AND id != %s"

            parameters.append(exclude_user_id)

        query += ")"

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(
                query,
                tuple(parameters)
            )

            return bool(cursor.fetchone()[0])
    # ========================================================
    # SECURITY TOKEN INVALIDATION
    # ========================================================

    @staticmethod
    def _invalidate_tokens_with_cursor(
        cursor,
        user_id,
        password_reset=True,
        email_verification=True
    ):
        """
        Invalidate unused security tokens using an
        existing database transaction.

        The calling operation must already hold the
        corresponding user account row lock.

        Previously consumed or invalidated tokens
        remain unchanged.
        """

        User.validate_user_id(user_id)

        invalidated_count = 0

        if password_reset:

            cursor.execute("""
                UPDATE password_reset_tokens
                SET invalidated_at = UTC_TIMESTAMP()
                WHERE user_id = %s
                  AND used_at IS NULL
                  AND invalidated_at IS NULL
            """, (
                user_id,
            ))

            invalidated_count += cursor.rowcount

        if email_verification:

            cursor.execute("""
                UPDATE email_verification_tokens
                SET invalidated_at = UTC_TIMESTAMP()
                WHERE user_id = %s
                  AND used_at IS NULL
                  AND invalidated_at IS NULL
            """, (
                user_id,
            ))

            invalidated_count += cursor.rowcount

        return invalidated_count

    # ========================================================
    # UPDATE ACCOUNT INFORMATION
    # ========================================================

    @staticmethod
    def update_username(
        user_id,
        username,
        connection=None
    ):

        User.validate_user_id(user_id)

        username = User.validate_username(username)

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users
                SET username = %s
                WHERE id = %s
            """, (
                username,
                user_id
            ))

            return cursor.rowcount > 0

    @staticmethod
    def _update_email_with_cursor(
        cursor,
        user_id,
        email,
        connection
    ):
        """
        Update an email using an existing transaction.

        Changing the email invalidates verification,
        existing sessions and unused security tokens,
        disables optional email notifications and
        cancels outstanding email deliveries.
        """

        from Model.notification_model import Notification

        cursor.execute("""
            UPDATE users
            SET
                email = %s,
                email_verified_at = NULL,
                session_version = session_version + 1
            WHERE id = %s
              AND BINARY email != BINARY %s
        """, (
            email,
            user_id,
            email
        ))

        changed = cursor.rowcount > 0

        if changed:

            User._invalidate_tokens_with_cursor(
                cursor=cursor,
                user_id=user_id
            )

            # ----------------------------------------
            # Cancel outstanding email deliveries
            # when the email address changes
            # ----------------------------------------

            Notification.cancel_user_deliveries(
                user_id=user_id,
                connection=connection,
                channel="Email",
                error_code="ContactChanged"
            )

            # ----------------------------------------
            # Disable optional email notifications
            # when the email address changes
            # ----------------------------------------

            cursor.execute("""
                UPDATE user_preferences
                SET email_notifications = FALSE
                WHERE user_id = %s
            """, (
                user_id,
            ))

        return changed

    @staticmethod
    def update_email(
        user_id,
        email,
        connection=None
    ):

        User.validate_user_id(user_id)

        email = User.validate_email(email)

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, conn):

            return User._update_email_with_cursor(
                cursor,
                user_id,
                email,
                conn
            )

    def update(self, connection=None):
        """
        Update the username and email of an existing user.

        Passwords and account statuses are handled through
        their dedicated security methods.
        """

        self.validate_user_id(self.id)

        self.username = self.validate_username(
            self.username
        )

        self.email = self.validate_email(
            self.email
        )

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, conn):

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                self.id,
            ))

            if cursor.fetchone() is None:

                raise ValueError(
                    "User account not found."
                )

            cursor.execute("""
                UPDATE users
                SET username = %s
                WHERE id = %s
            """, (
                self.username,
                self.id
            ))

            self._update_email_with_cursor(
                cursor,
                self.id,
                self.email,
                conn
            )

        return True

    # ========================================================
    # PASSWORD MANAGEMENT
    # ========================================================

    @staticmethod
    def update_password_hash(
        user_id,
        password_hash,
        connection=None
    ):

        User.validate_user_id(user_id)

        password_hash = User.validate_password_hash(
            password_hash
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users
                SET
                    password_hash = %s,
                    session_version = session_version + 1
                WHERE id = %s
            """, (
                password_hash,
                user_id
            ))

            changed = cursor.rowcount > 0

            if changed:

                User._invalidate_tokens_with_cursor(
                    cursor=cursor,
                    user_id=user_id,
                    password_reset=True,
                    email_verification=False
                )

            return changed

    # ========================================================
    # ACCOUNT STATUS MANAGEMENT
    # ========================================================

    @staticmethod
    def update_account_status(
        user_id,
        account_status,
        connection
    ):
        """
        Apply an authorized non-active account status.

        The Logic layer must validate administrative
        authority, account transitions and last-admin
        protections before calling this method.

        Outstanding external notification deliveries
        are cancelled within the same transaction.
        """

        from Model.notification_model import Notification

        User.validate_user_id(user_id)

        User.validate_account_status(account_status)

        if account_status not in (
            "Suspended",
            "Rejected",
            "Disabled"
        ):

            raise ValueError(
                "Use the dedicated account lifecycle method."
            )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Account status changes require "
                "an active shared transaction."
            )

        allowed_previous_statuses = {
            "Suspended": ("Active",),
            "Rejected": ("Pending",),
            "Disabled": ("Active", "Suspended")
        }

        previous_statuses = (
            allowed_previous_statuses[account_status]
        )

        placeholders = ", ".join(
            ["%s"] * len(previous_statuses)
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute(f"""
                UPDATE users
                SET
                    account_status = %s,
                    session_version = session_version + 1
                WHERE id = %s
                  AND account_status IN ({placeholders})
            """, (
                account_status,
                user_id,
                *previous_statuses
            ))

            changed = cursor.rowcount > 0

            if changed:

                User._invalidate_tokens_with_cursor(
                    cursor=cursor,
                    user_id=user_id
                )

                # ----------------------------------------
                # Cancel outstanding external deliveries
                # when the account becomes inactive
                # ----------------------------------------

                Notification.cancel_user_deliveries(
                    user_id=user_id,
                    connection=connection,
                    error_code="AccountInactive"
                )

            return changed

    # ========================================================
    # VOLUNTEER ACCOUNT APPROVAL
    # ========================================================

    @staticmethod
    def approve(
        user_id,
        approved_by,
        connection
    ):
        """
        Activate a pending Volunteer account after its
        application has been approved.

        Application review, role assignment, activation
        and audit logging must share one transaction.
        """

        User.validate_user_id(user_id)
        User.validate_user_id(approved_by)

        if user_id == approved_by:

            raise ValueError(
                "Users cannot approve their own accounts."
            )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Account approval requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users u
                SET
                    u.account_status = 'Active',
                    u.approved_by = %s,
                    u.approved_at = UTC_TIMESTAMP(),
                    u.session_version = u.session_version + 1
                WHERE u.id = %s
                  AND u.account_status = 'Pending'
                  AND EXISTS (
                      SELECT 1
                      FROM account_applications a
                      JOIN roles r
                        ON r.id = a.requested_role_id
                      WHERE a.user_id = u.id
                        AND a.application_status = 'Approved'
                        AND a.reviewed_by = %s
                        AND r.name = 'Volunteer'
                  )
                  AND EXISTS (
                      SELECT 1
                      FROM user_roles ur
                      JOIN roles r
                        ON r.id = ur.role_id
                      WHERE ur.user_id = u.id
                        AND r.name = 'Volunteer'
                  )
            """, (
                approved_by,
                user_id,
                approved_by
            ))

            return cursor.rowcount > 0

    # ========================================================
    # RESTORE ACCOUNT
    # ========================================================

    @staticmethod
    def restore(
        user_id,
        connection
    ):
        """
        Restore a previously active suspended or disabled
        account.

        Supports both administratively approved accounts
        and self-service Attendee or Donor accounts.

        Previously cancelled notification deliveries
        remain cancelled. Restoring an account does not
        reactivate historical delivery attempts.
        """

        User.validate_user_id(user_id)

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Account restoration requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users u
                SET
                    u.account_status = 'Active',
                    u.session_version = u.session_version + 1
                WHERE u.id = %s
                  AND u.account_status IN (
                      'Suspended',
                      'Disabled'
                  )
                  AND EXISTS (
                      SELECT 1
                      FROM user_roles ur
                      JOIN roles r
                        ON r.id = ur.role_id
                      WHERE ur.user_id = u.id
                        AND (
                            u.approved_at IS NOT NULL
                            OR r.name IN (
                                'Attendee',
                                'Donor'
                            )
                        )
                  )
            """, (
                user_id,
            ))

            changed = cursor.rowcount > 0

            if changed:

                User._invalidate_tokens_with_cursor(
                    cursor=cursor,
                    user_id=user_id
                )

            return changed

    # ========================================================
    # EMAIL VERIFICATION
    # ========================================================

    @staticmethod
    def verify_email(
        user_id,
        expected_email,
        connection
    ):
        """
        Mark the current email address as verified.

        Token validation and consumption must occur in
        the same transaction as this operation.
        """

        User.validate_user_id(user_id)

        expected_email = User.validate_email(
            expected_email
        )

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Email verification requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users
                SET email_verified_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND BINARY email = BINARY %s
                  AND email_verified_at IS NULL
            """, (
                user_id,
                expected_email
            ))

            return cursor.rowcount > 0

    # ========================================================
    # LOGIN TRACKING
    # ========================================================

    @staticmethod
    def update_last_login(
        user_id,
        expected_session_version,
        connection=None
    ):

        User.validate_user_id(user_id)

        if (
            type(expected_session_version) is not int
            or expected_session_version < 1
        ):

            raise ValueError(
                "Invalid session version."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users
                SET last_login = UTC_TIMESTAMP()
                WHERE id = %s
                  AND account_status = 'Active'
                  AND session_version = %s
            """, (
                user_id,
                expected_session_version
            ))

            if cursor.rowcount > 0:
                return True

            # A login within the same second may not
            # change the stored timestamp.

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                  AND account_status = 'Active'
                  AND session_version = %s
                FOR UPDATE
            """, (
                user_id,
                expected_session_version
            ))

            return cursor.fetchone() is not None

    # ========================================================
    # SESSION MANAGEMENT
    # ========================================================

    @staticmethod
    def get_session_version(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT session_version
                FROM users
                WHERE id = %s
            """, (
                user_id,
            ))

            record = cursor.fetchone()

            return record[0] if record else None

    @staticmethod
    def increment_session_version(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                UPDATE users
                SET session_version = session_version + 1
                WHERE id = %s
            """, (
                user_id,
            ))

            if cursor.rowcount == 0:
                return None

            cursor.execute("""
                SELECT session_version
                FROM users
                WHERE id = %s
            """, (
                user_id,
            ))

            return cursor.fetchone()[0]

    # ========================================================
    # DELETE USER ACCOUNT
    # ========================================================

    @staticmethod
    def delete(
        user_id,
        connection
    ):
        """
        Permanently delete an authorized user account.

        The Logic layer must validate permissions,
        restrictions, record retention, last-admin
        protection and audit requirements.
        """

        User.validate_user_id(user_id)

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Account deletion requires "
                "an active shared transaction."
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                DELETE FROM users
                WHERE id = %s
            """, (
                user_id,
            ))

            return cursor.rowcount > 0


# ============================================================
# END OF USER ACCOUNT MODEL
# ============================================================