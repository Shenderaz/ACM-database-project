import secrets
import unittest

from Database.database import get_connection, get_database_config, is_test_mode
from Model.contributor_role_model import ContributorRole
from Model.restriction_model import PersonRestriction
from Logic import authorization as auth
from Logic.logic_utils import AuthenticationError, AuthorizationError
from Model.permission_model import Permission
from Model.role_model import Role


# ============================================================
# AUTHORIZATION INTEGRATION TESTS
# ============================================================

@unittest.skipUnless(is_test_mode(), "Requires ACM_TEST_MODE=1.")
class AuthorizationIntegrationTests(unittest.TestCase):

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
        self.prefix = "authorization_test_" + secrets.token_hex(8)
        self.admin = self.make_user("Admin")
        self.volunteer = self.make_user("Volunteer")
        self.attendee = self.make_user("Attendee")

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

    # ============================================================
    # SESSION AND PERMISSION CHECKS
    # ============================================================

    def check(self, function, user_id, *args):

        return function(
            user_id,
            self.version(user_id),
            *args,
            connection=self.connection
        )

    def deny_permission(self, user_id, name):

        self.cursor.execute("""
            INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by)
            SELECT %s, id, FALSE, %s FROM permissions WHERE name = %s
        """, (user_id, self.admin, name))
        self.assertEqual(self.cursor.rowcount, 1)

    def test_active_verified_access(self):

        identity = self.check(auth.require_full_access, self.volunteer)
        self.assertEqual(identity.user_id, self.volunteer)
        self.assertTrue(identity.has_full_access)

    def test_pending_limited_access(self):

        user = self.make_user("Attendee", "Pending")
        self.assertFalse(self.check(auth.require_authenticated, user).has_full_access)
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_full_access, user)

    def test_unverified_limited_access(self):

        self.cursor.execute("UPDATE users SET email_verified_at = NULL WHERE id = %s", (self.attendee,))
        self.assertFalse(self.check(auth.require_authenticated, self.attendee).has_full_access)
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_permission, self.attendee, "profile.view_own")

    def test_inactive_account_denied(self):

        for status in ("Suspended", "Disabled", "Rejected"):

            with self.subTest(status=status):
                user = self.make_user("Attendee", status)
                with self.assertRaises(AuthenticationError):
                    self.check(auth.require_authenticated, user)

    def test_core_role_and_permission(self):

        self.check(auth.require_role, self.volunteer, "Volunteer")
        self.check(auth.require_permission, self.volunteer, "inventory.view")
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_role, self.attendee, "Volunteer")
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_permission, self.attendee, "inventory.view")

    def test_all_and_any_permissions(self):

        self.check(auth.require_all_permissions, self.volunteer, ["inventory.view", "profile.view_own"])
        self.check(auth.require_any_permission, self.volunteer, ["inventory.view", "inventory.create"])
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_all_permissions, self.volunteer, ["inventory.view", "inventory.create"])
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_any_permission, self.volunteer, ["inventory.create", "inventory.delete"])

    def test_admin_permission_denial(self):

        self.check(auth.require_admin, self.admin, "users.assign_roles")
        self.deny_permission(self.admin, "users.assign_roles")
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_admin, self.admin, "users.assign_roles")
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_admin, self.volunteer, "inventory.view")

    def test_contributor_grant_and_core_role_removal(self):

        role = ContributorRole(self.prefix + "_role")
        role.save(self.admin, self.connection)
        Role.assign_role(self.volunteer, "Attendee", self.admin, self.connection)
        ContributorRole.assign_role(self.volunteer, role.id, self.admin, self.connection)
        ContributorRole.set_permission(role.id, "inventory.create", True, self.admin, self.connection)
        self.check(auth.require_permission, self.volunteer, "inventory.create")
        old_version = self.version(self.volunteer)
        Role.remove_role(self.volunteer, "Volunteer", self.admin, self.connection)
        with self.assertRaises(AuthenticationError):
            auth.require_authenticated(self.volunteer, old_version, connection=self.connection)
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_permission, self.volunteer, "inventory.create")

    # ============================================================
    # ROLE AND EFFECTIVE PERMISSION MODEL CHECKS
    # ============================================================

    def test_batch_role_retrieval(self):

        unassigned = self.make_user("Attendee")
        self.cursor.execute("DELETE FROM user_roles WHERE user_id = %s", (unassigned,))
        Role.assign_role(self.volunteer, "Attendee", self.admin, self.connection)
        ids = [self.volunteer, unassigned, self.admin, self.volunteer, self.attendee]
        expected = {
            uid: Role.get_user_role_names(uid, self.connection)
            for uid in set(ids)
        }
        self.assertEqual(expected[unassigned], [])
        self.assertEqual(Role.get_role_names_for_users(ids, self.connection), expected)
        self.assertEqual(Role.get_role_names_for_users([], self.connection), {})

    def test_batch_role_validation(self):

        for ids in ("7", None, [True], [0], [2147483648], list(range(1, 502))):

            with self.subTest(ids=ids):
                with self.assertRaises(ValueError):
                    Role.get_role_names_for_users(ids, self.connection)

    def test_role_membership_and_active_status(self):

        user = self.make_user("Admin", "Suspended")
        self.assertTrue(Role.has_role(user, "Admin", self.connection))
        self.assertFalse(Role.has_active_role(user, "Admin", self.connection))
        self.assertFalse(Role.is_admin(user, self.connection))
        self.assertTrue(Role.is_admin(self.admin, self.connection))

    def test_role_collection_checks(self):

        Role.assign_role(self.volunteer, "Attendee", self.admin, self.connection)
        self.assertTrue(Role.has_all_roles(self.volunteer, ["Volunteer", "Attendee"], self.connection))
        self.assertTrue(Role.has_any_role(self.volunteer, ["Admin", "Volunteer"], self.connection))
        self.assertFalse(Role.has_all_roles(self.volunteer, ["Admin", "Volunteer"], self.connection))
        self.assertFalse(Role.has_any_role(self.volunteer, ["Admin"], self.connection))
        for check in (Role.has_all_roles, Role.has_any_role):
            self.assertFalse(check(self.volunteer, [], self.connection))
            with self.assertRaises(ValueError):
                check(self.volunteer, "Volunteer", self.connection)

    def permission_details(self, user_id, name):

        return next(
            p for p in Permission.get_permission_details(user_id, self.connection)
            if p["name"] == name
        )

    def test_effective_permission_sources(self):

        name = "inventory.create"
        details = self.permission_details(self.volunteer, name)
        self.assertFalse(details["is_allowed"])
        self.assertEqual(details["source"], "default_deny")
        role = ContributorRole(self.prefix + "_combined")
        role.save(self.admin, self.connection)
        ContributorRole.assign_role(self.volunteer, role.id, self.admin, self.connection)
        ContributorRole.set_permission(role.id, name, True, self.admin, self.connection)
        details = self.permission_details(self.volunteer, name)
        self.assertEqual(details["source"], "contributor_role")
        self.assertTrue(details["is_allowed"])
        self.cursor.execute("""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
            WHERE r.name = 'Volunteer' AND p.name = %s
        """, (name,))
        self.assertEqual(self.cursor.rowcount, 1)
        details = self.permission_details(self.volunteer, name)
        self.assertTrue(details["role_granted"])
        self.assertTrue(details["contributor_granted"])
        self.assertTrue(details["is_allowed"])
        self.assertEqual(details["source"], "authorization_and_contributor")
        self.deny_permission(self.volunteer, name)
        details = self.permission_details(self.volunteer, name)
        self.assertFalse(details["is_allowed"])
        self.assertEqual(details["source"], "individual_deny")

    def test_inactive_account_overrides_individual_allow(self):

        name = "inventory.create"
        Permission.allow_user_permission(self.volunteer, name, self.admin, self.connection)
        details = self.permission_details(self.volunteer, name)
        self.assertTrue(details["is_allowed"])
        self.assertEqual(details["source"], "individual_allow")
        self.cursor.execute("UPDATE users SET account_status = 'Suspended' WHERE id = %s", (self.volunteer,))
        details = self.permission_details(self.volunteer, name)
        self.assertTrue(details["individual_override"])
        self.assertFalse(details["is_allowed"])
        self.assertEqual(details["source"], "inactive_account")
        self.assertEqual(Permission.get_effective_permission_names(self.volunteer, self.connection), set())

    def test_protected_permission_rejects_legacy_grants(self):

        name = "users.assign_roles"
        self.cursor.execute("""
            INSERT INTO user_permissions (user_id, permission_id, is_allowed, modified_by)
            SELECT %s, id, TRUE, %s FROM permissions WHERE name = %s
        """, (self.volunteer, self.admin, name))
        self.assertEqual(self.cursor.rowcount, 1)
        details = self.permission_details(self.volunteer, name)
        self.assertTrue(details["individual_override"])
        self.assertTrue(details["protected"])
        self.assertFalse(details["is_allowed"])
        self.assertEqual(details["source"], "protected_permission")
        self.assertFalse(Permission.has_permission(self.volunteer, name, self.connection))

    def test_permission_collection_consistency(self):

        names = Permission.get_effective_permission_names(self.volunteer, self.connection)
        self.assertIn("inventory.view", names)
        self.assertNotIn("inventory.create", names)
        self.assertTrue(Permission.has_permission(self.volunteer, "inventory.view", self.connection))
        self.assertTrue(Permission.has_any_permission(self.volunteer, ["inventory.view", "inventory.create"], self.connection))
        self.assertFalse(Permission.has_all_permissions(self.volunteer, ["inventory.view", "inventory.create"], self.connection))
        self.assertTrue(Permission.has_all_permissions(self.volunteer, names, self.connection))
        for check in (Permission.has_all_permissions, Permission.has_any_permission):
            self.assertFalse(check(self.volunteer, [], self.connection))
            with self.assertRaises(ValueError):
                check(self.volunteer, "inventory.view", self.connection)

    # ============================================================
    # OWNERSHIP AND PARTICIPATION
    # ============================================================

    def test_account_ownership(self):

        self.check(auth.require_account_owner, self.attendee, self.attendee)
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_account_owner, self.admin, self.attendee)

    def make_person(self, person_type, owner):

        statements = {
            "Donor": "INSERT INTO donors (fullname, preferred_contact, user_id) VALUES (%s, 'email', %s)",
            "Volunteer": "INSERT INTO volunteers (fullname, preferred_contact, user_id) VALUES (%s, 'email', %s)",
            "Attendee": "INSERT INTO attendees (personal_identifier, preferred_contact, entry_type, user_id) VALUES (%s, 'email', 'Staff Entry', %s)"
        }
        self.cursor.execute(statements[person_type], (self.prefix, owner))
        return self.cursor.lastrowid

    def test_linked_person_ownership(self):

        for person_type in ("Donor", "Volunteer", "Attendee"):

            with self.subTest(person_type=person_type):
                record_id = self.make_person(person_type, self.attendee)
                self.check(auth.require_person_owner, self.attendee, person_type, record_id)
                with self.assertRaises(AuthorizationError):
                    self.check(auth.require_person_owner, self.admin, person_type, record_id)
                unlinked_id = self.make_person(person_type, None)
                with self.assertRaises(AuthorizationError):
                    self.check(auth.require_person_owner, self.attendee, person_type, unlinked_id)

    def test_account_restriction_and_revocation(self):

        record_id = self.make_person("Attendee", self.attendee)
        self.check(auth.require_unrestricted_participation, self.attendee, "Attendee")
        restriction = PersonRestriction.create("User", self.attendee, "Attendee", "Test restriction", self.admin, self.connection)
        self.check(auth.require_full_access, self.attendee)
        self.check(auth.require_unrestricted_participation, self.attendee, "Donor")
        with self.assertRaises(AuthorizationError):
            self.check(auth.require_unrestricted_participation, self.attendee, "Attendee")
        with self.assertRaises(AuthorizationError):
            auth.require_unrestricted_person("Attendee", record_id, connection=self.connection)
        PersonRestriction.revoke(restriction.id, self.admin, self.connection)
        self.check(auth.require_unrestricted_participation, self.attendee, "Attendee")
        auth.require_unrestricted_person("Attendee", record_id, connection=self.connection)

    def test_legacy_restriction_applies_to_linked_account(self):

        record_id = self.make_person("Attendee", self.attendee)
        PersonRestriction.create("Attendee", record_id, "All", "Test restriction", self.admin, self.connection)
        for category in ("Attendee", "Donor", "Volunteer"):
            with self.assertRaises(AuthorizationError):
                self.check(auth.require_unrestricted_participation, self.attendee, category)

    # ============================================================
    # TRANSACTIONAL AUTHORIZATION
    # ============================================================

    def test_transactional_permission(self):

        # Fixtures are uncommitted in this transaction. This verifies
        # same-transaction checks, not cross-connection snapshot races.
        version = self.version(self.admin)
        identity = auth.require_transaction_permission(
            self.admin, version, "users.assign_roles", self.connection,
            admin_required=True, target_user_ids=(self.attendee,)
        )
        self.assertEqual(identity.user_id, self.admin)
        self.deny_permission(self.admin, "users.assign_roles")
        with self.assertRaises(AuthorizationError):
            auth.require_transaction_permission(
                self.admin, version, "users.assign_roles", self.connection,
                admin_required=True, target_user_ids=(self.attendee,)
            )


if __name__ == "__main__":

    unittest.main()
