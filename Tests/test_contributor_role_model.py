import secrets
import unittest

from Database.database import get_connection, get_database_config, is_test_mode
from Model.contributor_role_model import ContributorCategory, ContributorRole
from Model.permission_model import Permission
from Model.role_model import Role


# ============================================================
# CONTRIBUTOR MODEL INTEGRATION TESTS
# ============================================================

@unittest.skipUnless(is_test_mode(), "Requires ACM_TEST_MODE=1.")
class ContributorRoleModelTests(unittest.TestCase):

    def setUp(self):

        config = get_database_config()
        self.assertEqual(config["database"], "acm_test_database")
        self.assertEqual(config["user"], "acm_test_user")
        self.connection = get_connection()
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor(buffered=True)
        self.addCleanup(self.cursor.close)
        self.cursor.execute("SELECT DATABASE(), CURRENT_USER()")
        self.assertEqual(self.cursor.fetchone(), ("acm_test_database", "acm_test_user@localhost"))
        self.cursor.execute("SHOW GRANTS")
        grants = [row[0].replace("\\_", "_").lower() for row in self.cursor.fetchall()]
        self.assertEqual(len(grants), 2)
        self.assertTrue(any(g.startswith("grant usage on *.* to ") for g in grants))
        self.assertTrue(any(g.startswith("grant all privileges on `acm_test_database`.* to ") for g in grants))
        self.assertFalse(any("with grant option" in g for g in grants))
        self.connection.rollback()
        self.connection.start_transaction()
        self.addCleanup(self.connection.rollback)
        self.prefix = "contributor_test_" + secrets.token_hex(8)
        self.admin = self.make_user("Admin")
        self.volunteer = self.make_user("Volunteer")
        self.attendee = self.make_user("Attendee")
        self.role = ContributorRole(self.prefix + "_role", staffing_type="Single")
        self.role.save(self.admin, self.connection)

    def make_user(self, role, status="Active"):

        name = self.prefix + "_" + secrets.token_hex(5)
        self.cursor.execute("""
            INSERT INTO users (username, email, password_hash, account_status, email_verified_at)
            VALUES (%s, %s, %s, %s, UTC_TIMESTAMP())
        """, (name, name + "@example.invalid", "unused-test-fixture", status))
        user_id = self.cursor.lastrowid
        self.cursor.execute("""
            INSERT INTO user_roles (user_id, role_id)
            SELECT %s, id FROM roles WHERE name = %s
        """, (user_id, role))
        self.assertEqual(self.cursor.rowcount, 1)
        return user_id

    def version(self, user_id):

        self.cursor.execute("SELECT session_version FROM users WHERE id = %s", (user_id,))
        return self.cursor.fetchone()[0]

    def assign(self, user_id=None, primary=False):

        return ContributorRole.assign_role(
            self.volunteer if user_id is None else user_id,
            self.role.id, self.admin, self.connection, is_primary=primary
        )

    def test_category_creation_update_and_mapping(self):

        category = ContributorCategory(self.prefix + "_category")
        category.save(self.admin, self.connection)
        category.description = "Updated description"
        category.save(self.admin, self.connection)
        self.assertEqual(ContributorCategory.get_by_id(category.id, self.connection)["description"], category.description)
        self.assertTrue(ContributorRole.set_category(self.role.id, category.id, True, self.admin, self.connection))
        self.assertFalse(ContributorRole.set_category(self.role.id, category.id, True, self.admin, self.connection))
        self.assertEqual([r["id"] for r in ContributorRole.get_all(category_id=category.id, connection=self.connection)], [self.role.id])
        self.assertTrue(ContributorRole.set_category(self.role.id, category.id, False, self.admin, self.connection))
        self.assertEqual(ContributorRole.get_categories(self.role.id, self.connection), [])

    def test_role_update(self):
        self.role.description = "Updated duties"
        self.role.save(self.admin, self.connection)
        self.assertEqual(ContributorRole.get_by_id(self.role.id, self.connection)["description"], "Updated duties")

    def test_assignment_and_duplicate(self):
        version = self.version(self.volunteer)
        self.assertTrue(self.assign())
        self.assertEqual(self.version(self.volunteer), version + 1)
        self.assertFalse(self.assign())
        self.assertEqual(self.version(self.volunteer), version + 1)

    def test_single_staffing_is_not_global_limit(self):
        self.assertTrue(self.assign())
        self.assertTrue(self.assign(self.make_user("Volunteer")))
        self.assertEqual(len(ContributorRole.get_assigned_users(self.role.id, connection=self.connection)), 2)

    def test_admin_eligible(self):
        self.assertTrue(self.assign(self.admin))

    def test_attendee_ineligible(self):
        with self.assertRaises(ValueError):
            self.assign(self.attendee)

    def test_inactive_account_ineligible(self):
        with self.assertRaises(ValueError):
            self.assign(self.make_user("Volunteer", "Suspended"))

    def test_primary_replacement_and_clear(self):
        self.assertTrue(self.assign(primary=True))
        other = ContributorRole(self.prefix + "_other")
        other.save(self.admin, self.connection)
        ContributorRole.assign_role(self.volunteer, other.id, self.admin, self.connection, is_primary=True)
        rows = ContributorRole.get_user_roles(self.volunteer, connection=self.connection)
        self.assertEqual([r["id"] for r in rows if r["is_primary"]], [other.id])
        self.assertTrue(ContributorRole.set_primary(self.volunteer, other.id, False, self.admin, self.connection))
        self.assertFalse(any(r["is_primary"] for r in ContributorRole.get_user_roles(self.volunteer, connection=self.connection)))

    def test_deactivation_preserves_assignment(self):
        self.assign()
        version = self.version(self.volunteer)
        self.assertTrue(ContributorRole.set_active(self.role.id, False, self.admin, self.connection))
        self.assertEqual(self.version(self.volunteer), version + 1)
        self.assertEqual(len(ContributorRole.get_user_roles(self.volunteer, connection=self.connection)), 1)
        self.assertEqual(ContributorRole.get_user_roles(self.volunteer, active_only=True, connection=self.connection), [])
        with self.assertRaises(ValueError):
            self.assign(self.make_user("Volunteer"))
        self.assertTrue(ContributorRole.set_active(self.role.id, True, self.admin, self.connection))
        self.assertEqual(len(ContributorRole.get_user_roles(self.volunteer, active_only=True, connection=self.connection)), 1)

    def test_remove_assignment(self):
        self.assign()
        version = self.version(self.volunteer)
        self.assertTrue(ContributorRole.remove_role(self.volunteer, self.role.id, self.admin, self.connection))
        self.assertFalse(ContributorRole.remove_role(self.volunteer, self.role.id, self.admin, self.connection))
        self.assertEqual(self.version(self.volunteer), version + 1)

    def test_permission_grant_and_revoke(self):
        self.assign()
        version = self.version(self.volunteer)
        self.assertFalse(Permission.has_permission(self.volunteer, "inventory.create", self.connection))
        self.assertTrue(ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection))
        self.assertTrue(Permission.has_permission(self.volunteer, "inventory.create", self.connection))
        self.assertEqual(self.version(self.volunteer), version + 1)
        self.assertFalse(ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection))
        self.assertTrue(ContributorRole.set_permission(self.role.id, "inventory.create", False, self.admin, self.connection))
        self.assertFalse(Permission.has_permission(self.volunteer, "inventory.create", self.connection))
        self.assertEqual(self.version(self.volunteer), version + 2)

    def test_protected_permission_denied(self):
        with self.assertRaises(PermissionError):
            ContributorRole.set_permission(self.role.id, "users.assign_roles", True, self.admin, self.connection)

    def test_nonassignable_permission_denied(self):
        with self.assertRaises(PermissionError):
            ContributorRole.set_permission(self.role.id, "inventory.delete", True, self.admin, self.connection)

    def test_nonadmin_management_denied(self):
        with self.assertRaises(PermissionError):
            ContributorRole(self.prefix + "_denied").save(self.volunteer, self.connection)

    def test_explicit_admin_denial(self):
        self.cursor.execute("""
            INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by)
            SELECT %s, id, FALSE, %s FROM permissions WHERE name = 'contributors.manage_roles'
        """, (self.admin, self.admin))
        with self.assertRaises(PermissionError):
            ContributorRole(self.prefix + "_denied").save(self.admin, self.connection)

    def test_transaction_required(self):
        with self.assertRaises(RuntimeError):
            ContributorRole(self.prefix + "_denied").save(self.admin, None)

    def test_invalid_staffing_type(self):
        with self.assertRaises(ValueError):
            ContributorRole(self.prefix + "_invalid", staffing_type="Invalid").save(self.admin, self.connection)


    def assert_contributor_permission(self, expected):

        permissions = Permission.get_user_contributor_permissions(
            self.volunteer,
            connection=self.connection
        )
        self.assertEqual(
            "inventory.create" in {p["name"] for p in permissions},
            expected
        )
        details = next(
            p for p in Permission.get_permission_details(
                self.volunteer,
                connection=self.connection
            ) if p["name"] == "inventory.create"
        )
        self.assertEqual(details["contributor_granted"], expected)
        self.assertEqual(
            Permission.has_permission(
                self.volunteer,
                "inventory.create",
                self.connection
            ),
            expected
        )

    def test_core_role_removal_and_restoration(self):

        Role.assign_role(self.volunteer, "Attendee", self.admin, self.connection)
        self.assign()
        ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection)
        self.assert_contributor_permission(True)
        version = self.version(self.volunteer)
        self.assertTrue(Role.remove_role(self.volunteer, "Volunteer", self.admin, self.connection))
        self.assertEqual(self.version(self.volunteer), version + 1)
        self.assert_contributor_permission(False)
        self.assertEqual([r["id"] for r in ContributorRole.get_user_roles(self.volunteer, connection=self.connection)], [self.role.id])
        self.assertTrue(Role.assign_role(self.volunteer, "Volunteer", self.admin, self.connection))
        self.assert_contributor_permission(True)

    def test_inactive_account_cannot_inherit(self):

        self.assign()
        ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection)
        self.assert_contributor_permission(True)
        self.cursor.execute("UPDATE users SET account_status = 'Suspended' WHERE id = %s", (self.volunteer,))
        self.assert_contributor_permission(False)

    def test_inactive_contributor_role_cannot_inherit(self):

        self.assign()
        ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection)
        self.assert_contributor_permission(True)
        ContributorRole.set_active(self.role.id, False, self.admin, self.connection)
        self.assert_contributor_permission(False)
        ContributorRole.set_active(self.role.id, True, self.admin, self.connection)
        self.assert_contributor_permission(True)

    def test_individual_denial_overrides_contributor_grant(self):

        self.assign()
        ContributorRole.set_permission(self.role.id, "inventory.create", True, self.admin, self.connection)
        self.assert_contributor_permission(True)
        self.cursor.execute("""
            INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by)
            SELECT %s, id, FALSE, %s FROM permissions WHERE name = 'inventory.create'
        """, (self.volunteer, self.admin))
        details = next(
            p for p in Permission.get_permission_details(self.volunteer, self.connection)
            if p["name"] == "inventory.create"
        )
        self.assertTrue(details["contributor_granted"])
        self.assertFalse(details["is_allowed"])
        self.assertEqual(details["source"], "individual_deny")
        self.assertFalse(Permission.has_permission(self.volunteer, "inventory.create", self.connection))


if __name__ == "__main__":
    unittest.main()
