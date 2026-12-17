
from dataclasses import dataclass

from Model.user_model import User, user_cursor
from Model.role_model import Role


# ============================================================
# PERMISSION CONFIGURATION
# ============================================================

PERMISSION_COLUMNS = """
    p.id,
    p.name,
    p.module,
    p.description,
    p.contributor_assignable
"""

PROTECTED_PERMISSION_PREFIXES = (
    "users.",
    "contributors.",
    "audit.",
    "organization."
)


# ============================================================
# PERMISSION MODEL
# ============================================================

@dataclass(frozen=True)
class Permission:

    id: int
    name: str
    module: str
    description: str | None = None
    contributor_assignable: bool = False

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_permission_id(permission_id):

        if (
            type(permission_id) is not int
            or permission_id <= 0
        ):

            raise ValueError(
                "Invalid permission ID."
            )

        return permission_id

    @staticmethod
    def validate_permission_name(permission_name):

        if not isinstance(permission_name, str):

            raise ValueError(
                "Permission name must be a string."
            )

        permission_name = permission_name.strip()

        if (
            not permission_name
            or len(permission_name) > 100
        ):

            raise ValueError(
                "Invalid permission name length."
            )

        parts = permission_name.split(".")

        allowed_characters = (
            "abcdefghijklmnopqrstuvwxyz"
            "0123456789_"
        )

        if (
            len(parts) != 2
            or any(not part for part in parts)
            or any(
                character not in allowed_characters
                for part in parts
                for character in part
            )
        ):

            raise ValueError(
                "Invalid permission name format."
            )

        return permission_name

    @staticmethod
    def validate_module(module):

        if not isinstance(module, str):

            raise ValueError(
                "Module must be a string."
            )

        module = module.strip()

        if not module or len(module) > 50:

            raise ValueError(
                "Invalid permission module."
            )

        return module

    @staticmethod
    def validate_is_allowed(is_allowed):

        if isinstance(is_allowed, bool):
            return is_allowed

        if (
            type(is_allowed) is int
            and is_allowed in (0, 1)
        ):

            return bool(is_allowed)

        raise ValueError(
            "Permission override must be True or False."
        )

    @staticmethod
    def is_protected_permission(permission_name):

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        return permission_name.startswith(
            PROTECTED_PERMISSION_PREFIXES
        )

    # ========================================================
    # RETRIEVE AVAILABLE PERMISSIONS
    # ========================================================

    @staticmethod
    def get_all(
        module=None,
        contributor_assignable=None,
        connection=None
    ):

        conditions = []
        parameters = []

        if module is not None:

            module = Permission.validate_module(
                module
            )

            conditions.append(
                "p.module = %s"
            )

            parameters.append(module)

        if contributor_assignable is not None:

            contributor_assignable = (
                Permission.validate_is_allowed(
                    contributor_assignable
                )
            )

            conditions.append(
                "p.contributor_assignable = %s"
            )

            parameters.append(
                contributor_assignable
            )

        where_clause = ""

        if conditions:

            where_clause = (
                " WHERE "
                + " AND ".join(conditions)
            )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PERMISSION_COLUMNS}
                FROM permissions p
                {where_clause}
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, tuple(parameters))

            return cursor.fetchall()

    @staticmethod
    def get_by_id(
        permission_id,
        connection=None
    ):

        Permission.validate_permission_id(
            permission_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PERMISSION_COLUMNS}
                FROM permissions p
                WHERE p.id = %s
            """, (
                permission_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_by_name(
        permission_name,
        connection=None
    ):

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PERMISSION_COLUMNS}
                FROM permissions p
                WHERE p.name = %s
            """, (
                permission_name,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_modules(connection=None):

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT DISTINCT module
                FROM permissions
                ORDER BY module ASC
            """)

            return [
                record[0]
                for record in cursor.fetchall()
            ]

    @staticmethod
    def get_contributor_assignable_permissions(
        connection=None
    ):

        permissions = Permission.get_all(
            contributor_assignable=True,
            connection=connection
        )

        return [
            permission
            for permission in permissions
            if not Permission.is_protected_permission(
                permission["name"]
            )
        ]

    # ========================================================
    # AUTHORIZATION ROLE PERMISSIONS
    # ========================================================

    @staticmethod
    def get_role_permissions(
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
                SELECT {PERMISSION_COLUMNS}
                FROM role_permissions rp
                JOIN permissions p
                  ON p.id = rp.permission_id
                JOIN roles r
                  ON r.id = rp.role_id
                WHERE r.name = %s
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                role_name,
            ))

            return cursor.fetchall()

    @staticmethod
    def get_user_role_permissions(
        user_id,
        connection=None
    ):
        """
        Retrieve permissions inherited from all assigned
        authorization roles.

        This method returns raw inheritance information,
        not final authorization decisions.
        """

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT DISTINCT
                    {PERMISSION_COLUMNS}
                FROM user_roles ur
                JOIN role_permissions rp
                  ON rp.role_id = ur.role_id
                JOIN permissions p
                  ON p.id = rp.permission_id
                WHERE ur.user_id = %s
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                user_id,
            ))

            return cursor.fetchall()

    # ========================================================
    # CONTRIBUTOR ROLE PERMISSIONS
    # ========================================================

    @staticmethod
    def get_contributor_role_permissions(
        contributor_role_id,
        connection=None
    ):

        Role.validate_role_id(
            contributor_role_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {PERMISSION_COLUMNS}
                FROM contributor_role_permissions crp
                JOIN permissions p
                  ON p.id = crp.permission_id
                JOIN contributor_roles cr
                  ON cr.id = crp.contributor_role_id
                WHERE crp.contributor_role_id = %s
                  AND cr.is_active = TRUE
                  AND p.contributor_assignable = TRUE
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                contributor_role_id,
            ))

            permissions = cursor.fetchall()

        return [
            permission
            for permission in permissions
            if not Permission.is_protected_permission(
                permission["name"]
            )
        ]

    @staticmethod
    def get_user_contributor_permissions(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT DISTINCT
                    {PERMISSION_COLUMNS}
                FROM user_contributor_roles ucr
                JOIN contributor_roles cr
                  ON cr.id = ucr.contributor_role_id
                JOIN contributor_role_permissions crp
                  ON crp.contributor_role_id = cr.id
                JOIN permissions p
                  ON p.id = crp.permission_id
                WHERE ucr.user_id = %s
                  AND EXISTS (
                      SELECT 1
                      FROM users u
                      JOIN user_roles ur
                        ON ur.user_id = u.id
                      JOIN roles r
                        ON r.id = ur.role_id
                      WHERE u.id = ucr.user_id
                        AND u.account_status = 'Active'
                        AND r.name IN ('Volunteer', 'Admin')
                  )
                  AND cr.is_active = TRUE
                  AND p.contributor_assignable = TRUE
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                user_id,
            ))

            permissions = cursor.fetchall()

        return [
            permission
            for permission in permissions
            if not Permission.is_protected_permission(
                permission["name"]
            )
        ]

    # ========================================================
    # INDIVIDUAL PERMISSION OVERRIDES
    # ========================================================

    @staticmethod
    def get_user_overrides(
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
                    {PERMISSION_COLUMNS},
                    up.is_allowed,
                    up.modified_by,
                    up.modified_at
                FROM user_permissions up
                JOIN permissions p
                  ON p.id = up.permission_id
                WHERE up.user_id = %s
                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                user_id,
            ))

            return cursor.fetchall()

    @staticmethod
    def get_user_override(
        user_id,
        permission_name,
        connection=None
    ):

        User.validate_user_id(user_id)

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {PERMISSION_COLUMNS},
                    up.is_allowed,
                    up.modified_by,
                    up.modified_at
                FROM user_permissions up
                JOIN permissions p
                  ON p.id = up.permission_id
                WHERE up.user_id = %s
                  AND p.name = %s
            """, (
                user_id,
                permission_name
            ))

            return cursor.fetchone()

    # ========================================================
    # EFFECTIVE PERMISSION EVALUATION
    # ========================================================

    @staticmethod
    def get_permission_details(
        user_id,
        connection=None
    ):
        """
        Evaluate all system permissions for a user.

        Permission precedence:

        1. Inactive accounts are denied.
        2. Protected permissions require the Admin role.
        3. Individual overrides take precedence.
        4. Authorization and contributor grants are combined.
        5. Permissions without a grant are denied.

        Account restrictions and resource ownership must
        be evaluated separately by the Logic layer.
        """

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {PERMISSION_COLUMNS},

                    u.account_status,

                    EXISTS (
                        SELECT 1
                        FROM user_roles ur
                        JOIN roles r
                          ON r.id = ur.role_id
                        WHERE ur.user_id = u.id
                          AND r.name = 'Admin'
                    ) AS is_admin,

                    EXISTS (
                        SELECT 1
                        FROM user_roles ur
                        JOIN role_permissions rp
                          ON rp.role_id = ur.role_id
                        WHERE ur.user_id = u.id
                          AND rp.permission_id = p.id
                    ) AS role_granted,

                    EXISTS (
                        SELECT 1
                        FROM user_contributor_roles ucr
                        JOIN contributor_roles cr
                          ON cr.id = ucr.contributor_role_id
                        JOIN contributor_role_permissions crp
                          ON crp.contributor_role_id = cr.id
                        WHERE ucr.user_id = u.id
                          AND crp.permission_id = p.id
                          AND u.account_status = 'Active'
                          AND EXISTS (
                              SELECT 1
                              FROM user_roles ur
                              JOIN roles r
                                ON r.id = ur.role_id
                              WHERE ur.user_id = u.id
                                AND r.name IN ('Volunteer', 'Admin')
                          )
                          AND cr.is_active = TRUE
                          AND p.contributor_assignable = TRUE
                    ) AS contributor_granted,

                    up.is_allowed AS individual_override

                FROM users u
                CROSS JOIN permissions p
                LEFT JOIN user_permissions up
                  ON up.user_id = u.id
                 AND up.permission_id = p.id

                WHERE u.id = %s

                ORDER BY
                    p.module ASC,
                    p.name ASC
            """, (
                user_id,
            ))

            permissions = cursor.fetchall()

        results = []

        for permission in permissions:

            protected = (
                Permission.is_protected_permission(
                    permission["name"]
                )
            )

            role_granted = bool(
                permission["role_granted"]
            )

            contributor_granted = (
                bool(permission["contributor_granted"])
                and not protected
            )

            individual_override = (
                permission["individual_override"]
            )

            if individual_override is not None:

                individual_override = bool(
                    individual_override
                )

            # --------------------------------------------
            # Account status takes precedence
            # --------------------------------------------

            if permission["account_status"] != "Active":

                allowed = False
                source = "inactive_account"

            # --------------------------------------------
            # Protected administrative permissions
            # --------------------------------------------

            elif protected and not permission["is_admin"]:

                allowed = False
                source = "protected_permission"

            # --------------------------------------------
            # Individual permission override
            # --------------------------------------------

            elif individual_override is not None:

                allowed = individual_override

                source = (
                    "individual_allow"
                    if allowed
                    else "individual_deny"
                )

            # --------------------------------------------
            # Combined inherited permissions
            # --------------------------------------------

            elif role_granted and contributor_granted:

                allowed = True
                source = "authorization_and_contributor"

            elif role_granted:

                allowed = True
                source = "authorization_role"

            elif contributor_granted:

                allowed = True
                source = "contributor_role"

            # --------------------------------------------
            # Default deny
            # --------------------------------------------

            else:

                allowed = False
                source = "default_deny"

            results.append({
                "id": permission["id"],
                "name": permission["name"],
                "module": permission["module"],
                "description": permission["description"],
                "contributor_assignable": bool(
                    permission["contributor_assignable"]
                ),
                "protected": protected,
                "role_granted": role_granted,
                "contributor_granted": contributor_granted,
                "individual_override": individual_override,
                "is_allowed": allowed,
                "source": source
            })

        return results

    @staticmethod
    def get_effective_permissions(
        user_id,
        connection=None
    ):

        permissions = Permission.get_permission_details(
            user_id,
            connection=connection
        )

        return [
            permission
            for permission in permissions
            if permission["is_allowed"]
        ]

    @staticmethod
    def get_effective_permission_names(
        user_id,
        connection=None
    ):

        permissions = Permission.get_effective_permissions(
            user_id,
            connection=connection
        )

        return {
            permission["name"]
            for permission in permissions
        }

    # ========================================================
    # PERMISSION CHECKS
    # ========================================================

    @staticmethod
    def has_permission(
        user_id,
        permission_name,
        connection=None
    ):

        User.validate_user_id(user_id)

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        effective_permissions = (
            Permission.get_effective_permission_names(
                user_id,
                connection=connection
            )
        )

        return permission_name in effective_permissions

    @staticmethod
    def _validate_permission_collection(
        permission_names
    ):

        if not isinstance(
            permission_names,
            (list, tuple, set, frozenset)
        ):

            raise ValueError(
                "Permission names must be a collection."
            )

        return {
            Permission.validate_permission_name(name)
            for name in permission_names
        }

    @staticmethod
    def has_any_permission(
        user_id,
        permission_names,
        connection=None
    ):

        User.validate_user_id(user_id)

        requested_permissions = (
            Permission._validate_permission_collection(
                permission_names
            )
        )

        if not requested_permissions:
            return False

        effective_permissions = (
            Permission.get_effective_permission_names(
                user_id,
                connection=connection
            )
        )

        return bool(
            requested_permissions.intersection(
                effective_permissions
            )
        )

    @staticmethod
    def has_all_permissions(
        user_id,
        permission_names,
        connection=None
    ):

        User.validate_user_id(user_id)

        requested_permissions = (
            Permission._validate_permission_collection(
                permission_names
            )
        )

        if not requested_permissions:
            return False

        effective_permissions = (
            Permission.get_effective_permission_names(
                user_id,
                connection=connection
            )
        )

        return requested_permissions.issubset(
            effective_permissions
        )

    # ========================================================
    # INTERNAL PERMISSION MANAGEMENT SUPPORT
    # ========================================================

    @staticmethod
    def _require_permission_manager(
        cursor,
        actor_id,
        accounts,
        admin_role_id
    ):
        """
        Require an active administrator with the effective
        users.manage_permissions permission.

        Uses locking reads to avoid stale authorization
        information during permission modifications.
        """

        Role._require_active_admin(
            cursor,
            actor_id,
            accounts,
            admin_role_id
        )

        cursor.execute("""
            SELECT id
            FROM permissions
            WHERE name = 'users.manage_permissions'
        """)

        permission = cursor.fetchone()

        if permission is None:

            raise RuntimeError(
                "Required management permission not found."
            )

        permission_id = permission[0]

        cursor.execute("""
            SELECT is_allowed
            FROM user_permissions
            WHERE user_id = %s
              AND permission_id = %s
            FOR UPDATE
        """, (
            actor_id,
            permission_id
        ))

        override = cursor.fetchone()

        if override is not None:

            if not bool(override[0]):

                raise PermissionError(
                    "Permission management access denied."
                )

            return True

        cursor.execute("""
            SELECT rp.role_id
            FROM user_roles ur
            JOIN role_permissions rp
              ON rp.role_id = ur.role_id
            WHERE ur.user_id = %s
              AND rp.permission_id = %s
            LIMIT 1
            FOR UPDATE
        """, (
            actor_id,
            permission_id
        ))

        if cursor.fetchone() is None:

            raise PermissionError(
                "Permission management access denied."
            )

        return True

    @staticmethod
    def _get_permission_id(
        cursor,
        permission_name
    ):

        cursor.execute("""
            SELECT id
            FROM permissions
            WHERE name = %s
        """, (
            permission_name,
        ))

        permission = cursor.fetchone()

        if permission is None:

            raise ValueError(
                "Permission not found."
            )

        return permission[0]

    # ========================================================
    # SET INDIVIDUAL PERMISSION OVERRIDE
    # ========================================================

    @staticmethod
    def set_user_override(
        user_id,
        permission_name,
        is_allowed,
        modified_by,
        connection
    ):
        """
        Explicitly allow or deny an individual permission.

        Protected administrative permissions cannot be
        modified through individual overrides.

        Audit logging must occur within the same shared
        transaction in the Logic layer.
        """

        User.validate_user_id(user_id)

        User.validate_user_id(modified_by)

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        is_allowed = Permission.validate_is_allowed(
            is_allowed
        )

        Role._require_transaction(connection)

        if user_id == modified_by:

            raise PermissionError(
                "Users cannot modify their own "
                "permission overrides."
            )

        if Permission.is_protected_permission(
            permission_name
        ):

            raise PermissionError(
                "Protected administrative permissions "
                "cannot be individually overridden."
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
                [user_id, modified_by]
            )

            Permission._require_permission_manager(
                cursor,
                modified_by,
                accounts,
                admin_role_id
            )

            if accounts[user_id] != "Active":

                raise PermissionError(
                    "Permission overrides require "
                    "an active target account."
                )

            permission_id = (
                Permission._get_permission_id(
                    cursor,
                    permission_name
                )
            )

            cursor.execute("""
                SELECT is_allowed
                FROM user_permissions
                WHERE user_id = %s
                  AND permission_id = %s
                FOR UPDATE
            """, (
                user_id,
                permission_id
            ))

            existing_override = cursor.fetchone()

            if existing_override is None:

                cursor.execute("""
                    INSERT INTO user_permissions (
                        user_id,
                        permission_id,
                        is_allowed,
                        modified_by
                    )
                    VALUES (%s, %s, %s, %s)
                """, (
                    user_id,
                    permission_id,
                    is_allowed,
                    modified_by
                ))

            else:

                if bool(existing_override[0]) == is_allowed:

                    return False

                cursor.execute("""
                    UPDATE user_permissions
                    SET
                        is_allowed = %s,
                        modified_by = %s,
                        modified_at = UTC_TIMESTAMP()
                    WHERE user_id = %s
                      AND permission_id = %s
                """, (
                    is_allowed,
                    modified_by,
                    user_id,
                    permission_id
                ))

            Role._increment_session_version(
                cursor,
                user_id
            )

            return True

    # ========================================================
    # ALLOW INDIVIDUAL PERMISSION
    # ========================================================

    @staticmethod
    def allow_user_permission(
        user_id,
        permission_name,
        modified_by,
        connection
    ):

        return Permission.set_user_override(
            user_id=user_id,
            permission_name=permission_name,
            is_allowed=True,
            modified_by=modified_by,
            connection=connection
        )

    # ========================================================
    # DENY INDIVIDUAL PERMISSION
    # ========================================================

    @staticmethod
    def deny_user_permission(
        user_id,
        permission_name,
        modified_by,
        connection
    ):

        return Permission.set_user_override(
            user_id=user_id,
            permission_name=permission_name,
            is_allowed=False,
            modified_by=modified_by,
            connection=connection
        )

    # ========================================================
    # REMOVE INDIVIDUAL PERMISSION OVERRIDE
    # ========================================================

    @staticmethod
    def remove_user_override(
        user_id,
        permission_name,
        modified_by,
        connection
    ):
        """
        Remove an individual override.

        The permission returns to its inherited state.
        Removing an override does not necessarily revoke
        the permission.
        """

        User.validate_user_id(user_id)

        User.validate_user_id(modified_by)

        permission_name = (
            Permission.validate_permission_name(
                permission_name
            )
        )

        Role._require_transaction(connection)

        if user_id == modified_by:

            raise PermissionError(
                "Users cannot modify their own "
                "permission overrides."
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
                [user_id, modified_by]
            )

            Permission._require_permission_manager(
                cursor,
                modified_by,
                accounts,
                admin_role_id
            )

            permission_id = (
                Permission._get_permission_id(
                    cursor,
                    permission_name
                )
            )

            cursor.execute("""
                DELETE FROM user_permissions
                WHERE user_id = %s
                  AND permission_id = %s
            """, (
                user_id,
                permission_id
            ))

            if cursor.rowcount == 0:
                return False

            Role._increment_session_version(
                cursor,
                user_id
            )

            return True


# ============================================================
# END OF PERMISSION MODEL
# ============================================================
