from dataclasses import dataclass

from Model.user_model import User, user_cursor
from Model.role_model import Role
from Model.permission_model import Permission


# ============================================================
# CONTRIBUTOR CONFIGURATION
# ============================================================

STAFFING_TYPES = ("Single", "Multiple")
CATEGORY_TYPES = ("Program", "Administration")


# ============================================================
# CONTRIBUTOR MANAGEMENT SECURITY
# ============================================================

def _authorize(cursor, actor_id, permission_name, target_ids=()):

    User.validate_user_id(actor_id)

    for user_id in target_ids:
        User.validate_user_id(user_id)

    admin_role_id = Role._lock_admin_guard(cursor)

    accounts = Role._lock_accounts(
        cursor,
        [actor_id, *target_ids]
    )

    Role._require_active_admin(
        cursor,
        actor_id,
        accounts,
        admin_role_id
    )

    permission_id = Permission._get_permission_id(
        cursor,
        permission_name
    )

    cursor.execute("""
        SELECT is_allowed
        FROM user_permissions
        WHERE user_id = %s AND permission_id = %s
        FOR UPDATE
    """, (actor_id, permission_id))

    override = cursor.fetchone()

    if override is not None:
        allowed = bool(override[0])
    else:
        cursor.execute("""
            SELECT rp.role_id
            FROM user_roles ur
            JOIN role_permissions rp ON rp.role_id = ur.role_id
            WHERE ur.user_id = %s AND rp.permission_id = %s
            LIMIT 1 FOR UPDATE
        """, (actor_id, permission_id))

        allowed = cursor.fetchone() is not None

    if not allowed:
        raise PermissionError("Contributor management access denied.")

    return accounts


def _text(value, maximum, required=False):

    if value is None and not required:
        return None

    if not isinstance(value, str):
        raise ValueError("Invalid contributor text.")

    value = value.strip()

    if (required and not value) or len(value.encode("utf-8")) > maximum:
        raise ValueError("Invalid contributor text length.")

    return value or None


def _name(value):

    value = _text(value, 400, required=True)

    if len(value) > 100:
        raise ValueError("Name cannot exceed 100 characters.")

    return value


def _lock_role(cursor, role_id, active=False):

    Role.validate_role_id(role_id)

    cursor.execute("""
        SELECT is_active FROM contributor_roles
        WHERE id = %s FOR UPDATE
    """, (role_id,))

    record = cursor.fetchone()

    if record is None:
        raise ValueError("Contributor role not found.")

    if active and not record[0]:
        raise ValueError("Contributor role is inactive.")

    return bool(record[0])


def _eligible(cursor, user_id, accounts):

    if accounts[user_id] != "Active":
        raise ValueError("An active account is required.")

    cursor.execute("""
        SELECT ur.role_id FROM user_roles ur
        JOIN roles r ON r.id = ur.role_id
        WHERE ur.user_id = %s AND r.name IN ('Volunteer', 'Admin')
        LIMIT 1 FOR UPDATE
    """, (user_id,))

    if cursor.fetchone() is None:
        raise ValueError("A Volunteer or Admin role is required.")


def _invalidate_assigned_users(cursor, role_id):

    cursor.execute("""
        SELECT user_id FROM user_contributor_roles
        WHERE contributor_role_id = %s ORDER BY user_id FOR UPDATE
    """, (role_id,))

    for (user_id,) in cursor.fetchall():
        Role._increment_session_version(cursor, user_id)


# ============================================================
# CONTRIBUTOR CATEGORY MODEL
# ============================================================

@dataclass
class ContributorCategory:

    name: str
    category_type: str = "Program"
    description: str | None = None
    id: int | None = None

    @staticmethod
    def get_all(connection=None):

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("SELECT * FROM contributor_categories ORDER BY name")
            return cursor.fetchall()

    @staticmethod
    def get_by_id(category_id, connection=None):

        Role.validate_role_id(category_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("SELECT * FROM contributor_categories WHERE id = %s", (category_id,))
            return cursor.fetchone()

    def save(self, actor_id, connection):

        Role._require_transaction(connection)
        self.name = _name(self.name)
        self.description = _text(self.description, 65535)

        if self.category_type not in CATEGORY_TYPES:
            raise ValueError("Invalid contributor category type.")

        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, actor_id, "contributors.manage_roles")

            if self.id is None:
                cursor.execute("""
                    INSERT INTO contributor_categories (name, category_type, description)
                    VALUES (%s, %s, %s)
                """, (self.name, self.category_type, self.description))
                self.id = cursor.lastrowid
            else:
                Role.validate_role_id(self.id)
                cursor.execute("SELECT id FROM contributor_categories WHERE id = %s FOR UPDATE", (self.id,))
                if cursor.fetchone() is None:
                    raise ValueError("Contributor category not found.")
                cursor.execute("""
                    UPDATE contributor_categories SET name = %s, category_type = %s, description = %s
                    WHERE id = %s
                """, (self.name, self.category_type, self.description, self.id))

        return self.id


# ============================================================
# CONTRIBUTOR ROLE MODEL
# ============================================================

@dataclass
class ContributorRole:

    name: str
    staffing_type: str = "Multiple"
    description: str | None = None
    staffing_notes: str | None = None
    id: int | None = None

    @staticmethod
    def get_all(category_id=None, active_only=True, connection=None):

        if type(active_only) is not bool:
            raise ValueError("Invalid active filter.")

        conditions = []
        parameters = []

        if active_only:
            conditions.append("cr.is_active = TRUE")

        if category_id is not None:
            Role.validate_role_id(category_id)
            conditions.append("EXISTS (SELECT 1 FROM contributor_role_categories crc WHERE crc.contributor_role_id = cr.id AND crc.category_id = %s)")
            parameters.append(category_id)

        where = " WHERE " + " AND ".join(conditions) if conditions else ""

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(f"SELECT cr.* FROM contributor_roles cr {where} ORDER BY cr.name", tuple(parameters))
            return cursor.fetchall()

    @staticmethod
    def get_by_id(role_id, connection=None):

        Role.validate_role_id(role_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("SELECT * FROM contributor_roles WHERE id = %s", (role_id,))
            return cursor.fetchone()

    @staticmethod
    def get_categories(role_id, connection=None):

        Role.validate_role_id(role_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT cc.* FROM contributor_categories cc
                JOIN contributor_role_categories crc ON crc.category_id = cc.id
                WHERE crc.contributor_role_id = %s ORDER BY cc.name
            """, (role_id,))
            return cursor.fetchall()

    def save(self, actor_id, connection):

        Role._require_transaction(connection)
        self.name = _name(self.name)
        self.description = _text(self.description, 65535)
        self.staffing_notes = _text(self.staffing_notes, 65535)

        if self.staffing_type not in STAFFING_TYPES:
            raise ValueError("Invalid staffing type.")

        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, actor_id, "contributors.manage_roles")
            values = (self.name, self.staffing_type, self.description, self.staffing_notes)

            if self.id is None:
                cursor.execute("""
                    INSERT INTO contributor_roles (name, staffing_type, description, staffing_notes)
                    VALUES (%s, %s, %s, %s)
                """, values)
                self.id = cursor.lastrowid
            else:
                _lock_role(cursor, self.id)
                cursor.execute("""
                    UPDATE contributor_roles SET name = %s, staffing_type = %s,
                        description = %s, staffing_notes = %s WHERE id = %s
                """, (*values, self.id))

        return self.id

    @staticmethod
    def set_active(role_id, is_active, actor_id, connection):

        Role._require_transaction(connection)

        if type(is_active) is not bool:
            raise ValueError("Invalid active status.")

        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, actor_id, "contributors.manage_roles")
            if _lock_role(cursor, role_id) == is_active:
                return False
            cursor.execute("UPDATE contributor_roles SET is_active = %s WHERE id = %s", (is_active, role_id))
            _invalidate_assigned_users(cursor, role_id)
            return True

    @staticmethod
    def set_category(role_id, category_id, assigned, actor_id, connection):

        Role._require_transaction(connection)
        Role.validate_role_id(category_id)
        if type(assigned) is not bool:
            raise ValueError("Invalid category assignment.")

        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, actor_id, "contributors.manage_roles")
            _lock_role(cursor, role_id)
            cursor.execute("SELECT id FROM contributor_categories WHERE id = %s FOR UPDATE", (category_id,))
            if cursor.fetchone() is None:
                raise ValueError("Contributor category not found.")
            cursor.execute("SELECT category_id FROM contributor_role_categories WHERE contributor_role_id = %s AND category_id = %s FOR UPDATE", (role_id, category_id))
            exists = cursor.fetchone() is not None
            if exists == assigned:
                return False
            if assigned:
                cursor.execute("INSERT INTO contributor_role_categories (contributor_role_id, category_id) VALUES (%s, %s)", (role_id, category_id))
            else:
                cursor.execute("DELETE FROM contributor_role_categories WHERE contributor_role_id = %s AND category_id = %s", (role_id, category_id))
            return True

    @staticmethod
    def get_user_roles(user_id, active_only=False, connection=None):

        User.validate_user_id(user_id)
        if type(active_only) is not bool:
            raise ValueError("Invalid active filter.")
        condition = "AND cr.is_active = TRUE" if active_only else ""

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(f"""
                SELECT cr.*, ucr.is_primary, ucr.assigned_by, ucr.assigned_at
                FROM user_contributor_roles ucr
                JOIN contributor_roles cr ON cr.id = ucr.contributor_role_id
                WHERE ucr.user_id = %s {condition}
                ORDER BY ucr.is_primary DESC, cr.name
            """, (user_id,))
            return cursor.fetchall()

    @staticmethod
    def get_assigned_users(role_id, limit=100, offset=0, connection=None):

        Role.validate_role_id(role_id)
        if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid pagination.")

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT u.id AS user_id, u.username, u.account_status,
                    up.first_name, up.last_name, ucr.is_primary, ucr.assigned_at
                FROM user_contributor_roles ucr
                JOIN users u ON u.id = ucr.user_id
                LEFT JOIN user_profiles up ON up.user_id = u.id
                WHERE ucr.contributor_role_id = %s
                ORDER BY u.username, u.id LIMIT %s OFFSET %s
            """, (role_id, limit, offset))
            return cursor.fetchall()

    @staticmethod
    def assign_role(user_id, role_id, assigned_by, connection, is_primary=False):

        Role._require_transaction(connection)
        if type(is_primary) is not bool:
            raise ValueError("Invalid primary designation.")

        with user_cursor(connection=connection, write=True) as cursor:
            accounts = _authorize(cursor, assigned_by, "contributors.assign_roles", (user_id,))
            _eligible(cursor, user_id, accounts)
            _lock_role(cursor, role_id, active=True)
            cursor.execute("SELECT is_primary FROM user_contributor_roles WHERE user_id = %s AND contributor_role_id = %s FOR UPDATE", (user_id, role_id))
            existing = cursor.fetchone()
            if existing is not None:
                return False
            if is_primary:
                cursor.execute("UPDATE user_contributor_roles SET is_primary = FALSE WHERE user_id = %s AND is_primary = TRUE", (user_id,))
            cursor.execute("""
                INSERT INTO user_contributor_roles (user_id, contributor_role_id, is_primary, assigned_by)
                VALUES (%s, %s, %s, %s)
            """, (user_id, role_id, is_primary, assigned_by))
            Role._increment_session_version(cursor, user_id)
            return True

    @staticmethod
    def set_primary(user_id, role_id, is_primary, actor_id, connection):

        Role._require_transaction(connection)
        if type(is_primary) is not bool:
            raise ValueError("Invalid primary designation.")

        with user_cursor(connection=connection, write=True) as cursor:
            accounts = _authorize(cursor, actor_id, "contributors.assign_roles", (user_id,))
            if is_primary:
                _eligible(cursor, user_id, accounts)
            _lock_role(cursor, role_id, active=is_primary)
            cursor.execute("SELECT is_primary FROM user_contributor_roles WHERE user_id = %s AND contributor_role_id = %s FOR UPDATE", (user_id, role_id))
            existing = cursor.fetchone()
            if existing is None:
                raise ValueError("Contributor assignment not found.")
            if bool(existing[0]) == is_primary:
                return False
            if is_primary:
                cursor.execute("UPDATE user_contributor_roles SET is_primary = FALSE WHERE user_id = %s AND is_primary = TRUE", (user_id,))
            cursor.execute("UPDATE user_contributor_roles SET is_primary = %s WHERE user_id = %s AND contributor_role_id = %s", (is_primary, user_id, role_id))
            Role._increment_session_version(cursor, user_id)
            return True

    @staticmethod
    def remove_role(user_id, role_id, removed_by, connection):

        Role._require_transaction(connection)
        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, removed_by, "contributors.assign_roles", (user_id,))
            _lock_role(cursor, role_id)
            cursor.execute("DELETE FROM user_contributor_roles WHERE user_id = %s AND contributor_role_id = %s", (user_id, role_id))
            if not cursor.rowcount:
                return False
            Role._increment_session_version(cursor, user_id)
            return True

    @staticmethod
    def get_permissions(role_id, connection=None):

        Role.validate_role_id(role_id)
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT p.*, crp.assigned_by, crp.assigned_at
                FROM contributor_role_permissions crp
                JOIN permissions p ON p.id = crp.permission_id
                WHERE crp.contributor_role_id = %s ORDER BY p.name
            """, (role_id,))
            return cursor.fetchall()

    @staticmethod
    def set_permission(role_id, permission_name, granted, actor_id, connection):

        Role._require_transaction(connection)
        permission_name = Permission.validate_permission_name(permission_name)
        if type(granted) is not bool:
            raise ValueError("Invalid permission grant.")

        with user_cursor(connection=connection, write=True) as cursor:
            _authorize(cursor, actor_id, "contributors.manage_permissions")
            _lock_role(cursor, role_id, active=granted)
            cursor.execute("SELECT id, contributor_assignable FROM permissions WHERE name = %s FOR UPDATE", (permission_name,))
            permission = cursor.fetchone()
            if permission is None:
                raise ValueError("Permission not found.")
            permission_id, assignable = permission
            if granted and (not assignable or Permission.is_protected_permission(permission_name)):
                raise PermissionError("Permission cannot be granted to contributors.")
            cursor.execute("SELECT permission_id FROM contributor_role_permissions WHERE contributor_role_id = %s AND permission_id = %s FOR UPDATE", (role_id, permission_id))
            exists = cursor.fetchone() is not None
            if exists == granted:
                return False
            if granted:
                cursor.execute("INSERT INTO contributor_role_permissions (contributor_role_id, permission_id, assigned_by) VALUES (%s, %s, %s)", (role_id, permission_id, actor_id))
            else:
                cursor.execute("DELETE FROM contributor_role_permissions WHERE contributor_role_id = %s AND permission_id = %s", (role_id, permission_id))
            _invalidate_assigned_users(cursor, role_id)
            return True
