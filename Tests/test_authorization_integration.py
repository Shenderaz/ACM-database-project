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
