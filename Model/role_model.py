
from dataclasses import dataclass

from Model.user_model import User, user_cursor


# ============================================================
# AUTHORIZATION ROLE CONFIGURATION
# ============================================================

AUTHORIZATION_ROLES = (
    "Attendee",
    "Donor",
    "Volunteer",
    "Admin"
)

REQUESTABLE_ROLES = (
    "Volunteer",
)

ROLE_COLUMNS = """
    r.id,
    r.name,
    r.description
"""


# ============================================================
# AUTHORIZATION ROLE MODEL
# ============================================================

@dataclass(frozen=True)
class Role:

    id: int
    name: str
    description: str | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_role_id(role_id):

        if type(role_id) is not int or role_id <= 0:

            raise ValueError(
                "Invalid authorization role ID."
            )

        return role_id

    @staticmethod
    def validate_role_name(role_name):

        if not isinstance(role_name, str):

            raise ValueError(
                "Role name must be a string."
            )

        role_name = role_name.strip()

        if role_name not in AUTHORIZATION_ROLES:

            raise ValueError(
                "Invalid authorization role."
            )

        return role_name

    @staticmethod
    def validate_requestable_role(role_name):

        role_name = Role.validate_role_name(
            role_name
        )

        if role_name not in REQUESTABLE_ROLES:

            raise ValueError(
                "Only the Volunteer role can be requested."
            )

        return role_name

    @staticmethod
    def _require_transaction(connection):

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Authorization role changes require "
                "an active shared transaction."
            )

    # ========================================================
    # RETRIEVE AUTHORIZATION ROLES
    # ========================================================

    @staticmethod
    def get_all(connection=None):

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {ROLE_COLUMNS}
                FROM roles r
                ORDER BY r.id ASC
            """)

            return cursor.fetchall()

    @staticmethod
    def get_by_id(
        role_id,
        connection=None
    ):

        Role.validate_role_id(role_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {ROLE_COLUMNS}
                FROM roles r
                WHERE r.id = %s
            """, (
                role_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_by_name(
        role_name,
        connection=None
    ):

        role_name = Role.validate_role_name(
            role_name
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {ROLE_COLUMNS}
                FROM roles r
                WHERE r.name = %s
            """, (
                role_name,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_requestable_roles(connection=None):
        """
        Retrieve roles available through the public
        account application workflow.
        """

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {ROLE_COLUMNS}
                FROM roles r
                WHERE r.name = 'Volunteer'
            """)

            return cursor.fetchall()

    # ========================================================
    # RETRIEVE USER ROLE ASSIGNMENTS
    # ========================================================

    @staticmethod
    def get_user_roles(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {ROLE_COLUMNS},
                    ur.assigned_by,
                    ur.assigned_at
                FROM user_roles ur
                JOIN roles r
                  ON r.id = ur.role_id
                WHERE ur.user_id = %s
                ORDER BY r.id ASC
            """, (
                user_id,
            ))

            return cursor.fetchall()

    @staticmethod
    def get_user_role_names(
        user_id,
        connection=None
    ):

        roles = Role.get_user_roles(
            user_id,
            connection=connection
        )

        return [
            role["name"]
            for role in roles
        ]

    @staticmethod
    def get_role_names_for_users(
        user_ids,
        connection=None
    ):
        """
        Retrieve authorization role names for multiple
        user accounts in a single database query.

        Every requested user ID is included in the
        returned dictionary, even when no authorization
        roles are assigned.

        Intended for paginated administrative account
        listings and other batch retrieval workflows.
        """

        if not isinstance(
            user_ids,
            (list, tuple, set, frozenset)
        ):

            raise ValueError(
                "User IDs must be a collection."
            )

        # ------------------------------------------------
        # Validate and deduplicate user IDs
        # ------------------------------------------------

        validated_ids = set()

        for user_id in user_ids:

            User.validate_user_id(user_id)

            validated_ids.add(user_id)

        validated_ids = sorted(validated_ids)

        if len(validated_ids) > 500:

            raise ValueError(
                "A maximum of 500 user IDs "
                "may be retrieved at once."
            )

        # ------------------------------------------------
        # Initialize results
        # ------------------------------------------------

        role_names = {
            user_id: []
            for user_id in validated_ids
        }

        if not validated_ids:

            return role_names

        # ------------------------------------------------
        # Retrieve role assignments
        # ------------------------------------------------

        placeholders = ", ".join(
            ["%s"] * len(validated_ids)
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    ur.user_id,
                    r.name AS role_name
                FROM user_roles ur
                JOIN roles r
                  ON r.id = ur.role_id
                WHERE ur.user_id IN ({placeholders})
                ORDER BY
                    ur.user_id ASC,
                    r.id ASC
            """, (
                tuple(validated_ids)
            ))

            records = cursor.fetchall()

        # ------------------------------------------------
        # Group authorization roles by user
        # ------------------------------------------------

        for record in records:

            role_names[
                record["user_id"]
            ].append(
                record["role_name"]
            )

        return role_names

    @staticmethod
    def has_role(
        user_id,
        role_name,
        connection=None
    ):
        """
        Check role membership only.

        This method does not determine whether an account
        is active or has permission to perform an action.
        """

        User.validate_user_id(user_id)

        role_name = Role.validate_role_name(
            role_name
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1
                    FROM user_roles ur
                    JOIN roles r
                      ON r.id = ur.role_id
                    WHERE ur.user_id = %s
                      AND r.name = %s
                )
            """, (
                user_id,
                role_name
            ))

            return bool(cursor.fetchone()[0])

    @staticmethod
    def has_any_role(
        user_id,
        role_names,
        connection=None
    ):

        User.validate_user_id(user_id)

        if not isinstance(
            role_names,
            (list, tuple, set, frozenset)
        ):

            raise ValueError(
                "Role names must be a collection."
            )

        requested_roles = {
            Role.validate_role_name(role_name)
            for role_name in role_names
        }

        if not requested_roles:
            return False

        assigned_roles = set(
            Role.get_user_role_names(
                user_id,
                connection=connection
            )
        )

        return bool(
            assigned_roles.intersection(
                requested_roles
            )
        )

    @staticmethod
    def has_all_roles(
        user_id,
        role_names,
        connection=None
    ):

        User.validate_user_id(user_id)

        if not isinstance(
            role_names,
            (list, tuple, set, frozenset)
        ):

            raise ValueError(
                "Role names must be a collection."
            )

        requested_roles = {
            Role.validate_role_name(role_name)
            for role_name in role_names
        }

        if not requested_roles:
            return False

        assigned_roles = set(
            Role.get_user_role_names(
                user_id,
                connection=connection
            )
        )

        return requested_roles.issubset(
            assigned_roles
        )

    # ========================================================
    # ACTIVE ROLE CHECKS
    # ========================================================

    @staticmethod
    def has_active_role(
        user_id,
        role_name,
        connection=None
    ):
        """
        Check role membership and active account status.

        Individual permissions and restrictions must
        still be evaluated separately.
        """

        User.validate_user_id(user_id)

        role_name = Role.validate_role_name(
            role_name
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1
                    FROM users u
                    JOIN user_roles ur
                      ON ur.user_id = u.id
                    JOIN roles r
                      ON r.id = ur.role_id
                    WHERE u.id = %s
                      AND u.account_status = 'Active'
                      AND r.name = %s
                )
            """, (
                user_id,
                role_name
            ))

            return bool(cursor.fetchone()[0])

    @staticmethod
    def is_admin(
        user_id,
        connection=None
    ):

        return Role.has_active_role(
            user_id,
            "Admin",
            connection=connection
        )

    # ========================================================
    # RETRIEVE USERS BY ROLE
    # ========================================================

    @staticmethod
    def get_users_by_role(
        role_name,
        account_status=None,
        limit=100,
        offset=0,
        connection=None
    ):

        role_name = Role.validate_role_name(
            role_name
        )

        if type(limit) is not int or not 1 <= limit <= 500:

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        conditions = [
            "r.name = %s"
        ]

        parameters = [
            role_name
        ]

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

        where_clause = " AND ".join(
            conditions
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
                    u.id AS user_id,
                    u.username,
                    u.email,
                    u.account_status,
                    up.first_name,
                    up.last_name,
                    r.id AS role_id,
                    r.name AS role_name,
                    ur.assigned_by,
                    ur.assigned_at
                FROM user_roles ur
                JOIN users u
                  ON u.id = ur.user_id
                JOIN roles r
                  ON r.id = ur.role_id
                LEFT JOIN user_profiles up
                  ON up.user_id = u.id
                WHERE {where_clause}
                ORDER BY
                    up.last_name ASC,
                    up.first_name ASC,
                    u.username ASC,
                    u.id ASC
                LIMIT %s OFFSET %s
            """, (
                tuple(parameters)
            ))

            return cursor.fetchall()

    @staticmethod
    def count_users_by_role(
        role_name,
        account_status=None,
        connection=None
    ):

        role_name = Role.validate_role_name(
            role_name
        )

        conditions = [
            "r.name = %s"
        ]

        parameters = [
            role_name
        ]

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

        where_clause = " AND ".join(
            conditions
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM user_roles ur
                JOIN users u
                  ON u.id = ur.user_id
                JOIN roles r
                  ON r.id = ur.role_id
                WHERE {where_clause}
            """, (
                tuple(parameters)
            ))

            return cursor.fetchone()[0]

    @staticmethod
    def count_active_admins(connection=None):

        return Role.count_users_by_role(
            "Admin",
            account_status="Active",
            connection=connection
        )

    # ========================================================
    # INTERNAL ROLE MANAGEMENT SUPPORT
    # ========================================================

    @staticmethod
    def _lock_admin_guard(cursor):
        """
        Serialize administrative role and account lifecycle
        changes using the existing Admin role record.

        All operations that can reduce the number of active
        administrators must acquire this lock before
        acquiring user account locks.
        """

        cursor.execute("""
            SELECT id
            FROM roles
            WHERE name = 'Admin'
            FOR UPDATE
        """)

        admin_role = cursor.fetchone()

        if admin_role is None:

            raise RuntimeError(
                "Required Admin role not found."
            )

        return admin_role[0]

    @staticmethod
    def lock_admin_guard(connection):
        """
        Public transaction helper for administrative
        account lifecycle operations.
        """

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            return Role._lock_admin_guard(
                cursor
            )

    @staticmethod
    def _lock_accounts(
        cursor,
        user_ids
    ):
        """
        Lock account records in ascending ID order.
        """

        accounts = {}

        for user_id in sorted(set(user_ids)):

            cursor.execute("""
                SELECT
                    id,
                    account_status
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            account = cursor.fetchone()

            if account is None:

                raise ValueError(
                    "User account not found."
                )

            accounts[user_id] = account[1]

        return accounts

    @staticmethod
    def _get_role_id(
        cursor,
        role_name
    ):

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
                "Required authorization role not found."
            )

        return role[0]

    @staticmethod
    def _has_locked_role(
        cursor,
        user_id,
        role_id
    ):

        cursor.execute("""
            SELECT role_id
            FROM user_roles
            WHERE user_id = %s
              AND role_id = %s
            FOR UPDATE
        """, (
            user_id,
            role_id
        ))

        return cursor.fetchone() is not None

    @staticmethod
    def _require_active_admin(
        cursor,
        actor_id,
        accounts,
        admin_role_id
    ):

        if accounts[actor_id] != "Active":

            raise PermissionError(
                "An active administrator is required."
            )

        if not Role._has_locked_role(
            cursor,
            actor_id,
            admin_role_id
        ):

            raise PermissionError(
                "Only administrators can manage "
                "authorization roles."
            )

    @staticmethod
    def _increment_session_version(
        cursor,
        user_id
    ):

        cursor.execute("""
            UPDATE users
            SET session_version = session_version + 1
            WHERE id = %s
        """, (
            user_id,
        ))

        if cursor.rowcount != 1:

            raise RuntimeError(
                "Unable to invalidate user sessions."
            )

    # ========================================================
    # LAST ACTIVE ADMINISTRATOR PROTECTION
    # ========================================================

    @staticmethod
    def _get_active_admin_ids(
        cursor,
        admin_role_id
    ):
        """
        Retrieve current active administrators using
        a locking read rather than a stale snapshot.

        The Admin guard must already be locked.
        """

        cursor.execute("""
            SELECT u.id
            FROM users u
            JOIN user_roles ur
              ON ur.user_id = u.id
            WHERE ur.role_id = %s
              AND u.account_status = 'Active'
            ORDER BY u.id ASC
            FOR UPDATE
        """, (
            admin_role_id,
        ))

        return [
            record[0]
            for record in cursor.fetchall()
        ]

    @staticmethod
    def ensure_admin_removal_safe(
        user_id,
        connection
    ):
        """
        Prevent operations that would remove the final
        active administrator.

        The caller must use the same transaction for
        the subsequent account or role modification.
        """

        User.validate_user_id(user_id)

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            admin_role_id = Role._lock_admin_guard(
                cursor
            )

            accounts = Role._lock_accounts(
                cursor,
                [user_id]
            )

            if accounts[user_id] != "Active":
                return True

            if not Role._has_locked_role(
                cursor,
                user_id,
                admin_role_id
            ):

                return True

            active_admin_ids = (
                Role._get_active_admin_ids(
                    cursor,
                    admin_role_id
                )
            )

            if not any(
                admin_id != user_id
                for admin_id in active_admin_ids
            ):

                raise PermissionError(
                    "The last active administrator "
                    "cannot be removed, suspended, "
                    "disabled or deleted."
                )

            return True

    # ========================================================
    # ASSIGN AUTHORIZATION ROLE
    # ========================================================

    @staticmethod
    def assign_role(
        user_id,
        role_name,
        assigned_by,
        connection
    ):
        """
        Assign an authorization role through a trusted
        administrative workflow.

        The Logic layer must verify the actor's effective
        users.assign_roles permission and applicable
        restrictions before calling this method.

        Public registration must use the dedicated
        self-service activation workflow instead.
        """

        User.validate_user_id(user_id)

        User.validate_user_id(assigned_by)

        role_name = Role.validate_role_name(
            role_name
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            admin_role_id = Role._lock_admin_guard(
                cursor
            )

            accounts = Role._lock_accounts(
                cursor,
                [user_id, assigned_by]
            )

            Role._require_active_admin(
                cursor,
                assigned_by,
                accounts,
                admin_role_id
            )

            role_id = Role._get_role_id(
                cursor,
                role_name
            )

            if Role._has_locked_role(
                cursor,
                user_id,
                role_id
            ):

                return False

            target_status = accounts[user_id]

            # --------------------------------------------
            # Pending Volunteer account approval
            # --------------------------------------------

            if target_status == "Pending":

                if role_name != "Volunteer":

                    raise PermissionError(
                        "Pending accounts cannot receive "
                        "this authorization role."
                    )

                cursor.execute("""
                    SELECT id
                    FROM account_applications
                    WHERE user_id = %s
                      AND requested_role_id = %s
                      AND application_status = 'Approved'
                      AND reviewed_by = %s
                    LIMIT 1
                    FOR UPDATE
                """, (
                    user_id,
                    role_id,
                    assigned_by
                ))

                if cursor.fetchone() is None:

                    raise PermissionError(
                        "An approved Volunteer application "
                        "is required for a pending account."
                    )

            elif target_status != "Active":

                raise PermissionError(
                    "Authorization roles cannot be "
                    "assigned to inactive accounts."
                )

            # --------------------------------------------
            # Create role assignment
            # --------------------------------------------

            cursor.execute("""
                INSERT INTO user_roles (
                    user_id,
                    role_id,
                    assigned_by
                )
                VALUES (%s, %s, %s)
            """, (
                user_id,
                role_id,
                assigned_by
            ))

            Role._increment_session_version(
                cursor,
                user_id
            )

            return True

    # ========================================================
    # REMOVE AUTHORIZATION ROLE
    # ========================================================

    @staticmethod
    def remove_role(
        user_id,
        role_name,
        removed_by,
        connection
    ):
        """
        Remove an authorization role through a trusted
        administrative workflow.

        The Logic layer must validate effective permissions,
        restrictions and audit requirements.
        """

        User.validate_user_id(user_id)

        User.validate_user_id(removed_by)

        role_name = Role.validate_role_name(
            role_name
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            admin_role_id = Role._lock_admin_guard(
                cursor
            )

            accounts = Role._lock_accounts(
                cursor,
                [user_id, removed_by]
            )

            Role._require_active_admin(
                cursor,
                removed_by,
                accounts,
                admin_role_id
            )

            role_id = Role._get_role_id(
                cursor,
                role_name
            )

            if not Role._has_locked_role(
                cursor,
                user_id,
                role_id
            ):

                return False

            # --------------------------------------------
            # Protect the last active administrator
            # --------------------------------------------

            if (
                role_name == "Admin"
                and accounts[user_id] == "Active"
            ):

                active_admin_ids = (
                    Role._get_active_admin_ids(
                        cursor,
                        admin_role_id
                    )
                )

                if not any(
                    admin_id != user_id
                    for admin_id in active_admin_ids
                ):

                    raise PermissionError(
                        "The last active administrator "
                        "cannot lose the Admin role."
                    )

            # --------------------------------------------
            # Protect accounts from losing all roles
            # --------------------------------------------

            cursor.execute("""
                SELECT role_id
                FROM user_roles
                WHERE user_id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            assigned_roles = cursor.fetchall()

            if len(assigned_roles) <= 1:

                raise PermissionError(
                    "A user cannot lose their final "
                    "authorization role. Disable the "
                    "account instead."
                )

            # --------------------------------------------
            # Remove role assignment
            # --------------------------------------------

            cursor.execute("""
                DELETE FROM user_roles
                WHERE user_id = %s
                  AND role_id = %s
            """, (
                user_id,
                role_id
            ))

            if cursor.rowcount != 1:

                raise RuntimeError(
                    "Unable to remove authorization role."
                )

            # --------------------------------------------
            # Disable administrative interface
            # --------------------------------------------

            if role_name == "Admin":

                cursor.execute("""
                    UPDATE user_preferences
                    SET admin_view_enabled = FALSE
                    WHERE user_id = %s
                """, (
                    user_id,
                ))

            Role._increment_session_version(
                cursor,
                user_id
            )

            return True


# ============================================================
# END OF AUTHORIZATION ROLE MODEL
# ============================================================
