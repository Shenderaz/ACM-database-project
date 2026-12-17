import secrets
import unittest
from unittest.mock import patch

from Database.database import get_connection, get_database_config, is_test_mode
from Logic.authentication import (
    authenticate_user,
    change_password,
    hash_password,
    validate_session
)
from Logic.logic_utils import AccountAccessDenied, AuthenticationError
from Model.audit_model import AuditLog


# ============================================================
# AUTHENTICATION INTEGRATION TESTS
# ============================================================

@unittest.skipUnless(is_test_mode(), "Requires ACM_TEST_MODE=1.")
class AuthenticationIntegrationTests(unittest.TestCase):

    PASSWORD = "ACM-Integration-Password-2026"
    NEW_PASSWORD = "ACM-Updated-Password-2026"

    def setUp(self):

        config = get_database_config()
        self.assertEqual(config["database"], "acm_test_database")
        self.assertEqual(config["user"], "acm_test_user")

        self.connection = get_connection()
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor(buffered=True, dictionary=True)
        self.addCleanup(self.cursor.close)

        self.cursor.execute("SELECT DATABASE() AS db, CURRENT_USER() AS account")
        record = self.cursor.fetchone()
        self.assertEqual(record["db"], "acm_test_database")
        self.assertEqual(record["account"], "acm_test_user@localhost")

        self.cursor.execute("SHOW GRANTS")
        grants = [next(iter(row.values())).replace("\\_", "_").lower()
                  for row in self.cursor.fetchall()]
        self.assertEqual(len(grants), 2)
        self.assertTrue(any(g.startswith("grant usage on *.* to ") for g in grants))
        self.assertTrue(any(g.startswith("grant all privileges on `acm_test_database`.* to ") for g in grants))
        self.assertFalse(any("with grant option" in g for g in grants))
        self.connection.rollback()

        self.username = "auth_test_" + secrets.token_hex(12)
        self.email = self.username + "@example.invalid"
        self.user_id = None
        self.addCleanup(self.cleanup_fixture)
        self.cursor.execute("""
            INSERT INTO users
                (username, email, password_hash, account_status, email_verified_at)
            VALUES (%s, %s, %s, 'Active', UTC_TIMESTAMP())
        """, (self.username, self.email, hash_password(self.PASSWORD)))
        self.user_id = self.cursor.lastrowid
        self.connection.commit()

    def cleanup_fixture(self):

        self.connection.rollback()
        if self.user_id is not None:
            try:
                self.cursor.execute("""
                    DELETE FROM audit_logs
                    WHERE entity_type = 'User' AND entity_id = %s
                      AND performed_by = %s AND target_user_id = %s
                """, (self.user_id, self.user_id, self.user_id))
                self.cursor.execute("DELETE FROM users WHERE id = %s AND username = %s",
                                    (self.user_id, self.username))
                self.connection.commit()
            except BaseException:
                self.connection.rollback()
                raise

    def read_user(self):

        self.connection.rollback()
        self.cursor.execute("SELECT * FROM users WHERE id = %s", (self.user_id,))
        record = self.cursor.fetchone()
        self.connection.rollback()
        return record

    def audit_count(self):

        self.connection.rollback()
        self.cursor.execute("""
            SELECT COUNT(*) AS total FROM audit_logs
            WHERE action = 'PASSWORD_CHANGED' AND performed_by = %s
              AND target_user_id = %s AND entity_id = %s
        """, (self.user_id, self.user_id, self.user_id))
        total = self.cursor.fetchone()["total"]
        self.connection.rollback()
        return total

    def set_status(self, status, verified=True):

        self.cursor.execute("""
            UPDATE users SET account_status = %s,
                email_verified_at = CASE WHEN %s THEN UTC_TIMESTAMP() ELSE NULL END
            WHERE id = %s
        """, (status, verified, self.user_id))
        self.connection.commit()

    def test_username_login(self):

        result = authenticate_user(self.username, self.PASSWORD)
        self.assertEqual(result.user_id, self.user_id)
        self.assertTrue(result.has_full_access)
        self.assertIsNotNone(self.read_user()["last_login"])

    def test_email_login(self):

        self.assertEqual(authenticate_user(self.email, self.PASSWORD).user_id, self.user_id)

    def test_wrong_password(self):

        with self.assertRaises(AuthenticationError):
            authenticate_user(self.username, "incorrect")
        self.assertIsNone(self.read_user()["last_login"])

    def test_unknown_account(self):

        with self.assertRaises(AuthenticationError):
            authenticate_user(self.username + "_missing", self.PASSWORD)

    def test_pending_account(self):

        self.set_status("Pending")
        result = authenticate_user(self.username, self.PASSWORD)
        self.assertFalse(result.has_full_access)
        self.assertEqual(result.account_status, "Pending")
        self.assertIsNone(self.read_user()["last_login"])

    def test_unverified_account(self):

        self.set_status("Active", verified=False)
        result = authenticate_user(self.username, self.PASSWORD)
        self.assertFalse(result.has_full_access)
        self.assertFalse(result.email_verified)

    def test_inactive_accounts(self):

        for status in ("Rejected", "Suspended", "Disabled"):
            with self.subTest(status=status):
                self.set_status(status)
                with self.assertRaises(AuthenticationError):
                    authenticate_user(self.username, self.PASSWORD)

    def test_restricted_login_and_restoration(self):

        for status in ("Suspended", "Disabled"):
            with self.subTest(status=status):
                self.set_status("Active")
                result = authenticate_user(self.username, self.PASSWORD)
                self.cursor.execute("UPDATE users SET account_status = %s, session_version = session_version + 1 WHERE id = %s", (status, self.user_id))
                self.connection.commit()
                with self.assertRaises(AccountAccessDenied) as error:
                    validate_session(self.user_id, result.session_version)
                self.assertEqual(error.exception.account_status, status)
                with self.assertRaises(AccountAccessDenied):
                    authenticate_user(self.username, self.PASSWORD)
                with self.assertRaises(AuthenticationError) as wrong:
                    authenticate_user(self.username, "incorrect")
                self.assertIs(type(wrong.exception), AuthenticationError)
                self.cursor.execute("UPDATE users SET account_status = 'Active', session_version = session_version + 1 WHERE id = %s", (self.user_id,))
                self.connection.commit()
                self.assertTrue(authenticate_user(self.username, self.PASSWORD).has_full_access)
                with self.assertRaises(AuthenticationError):
                    validate_session(self.user_id, result.session_version)

    def test_session_invalidation(self):

        result = authenticate_user(self.username, self.PASSWORD)
        self.assertEqual(validate_session(self.user_id, result.session_version), result)
        self.cursor.execute("UPDATE users SET session_version = session_version + 1 WHERE id = %s", (self.user_id,))
        self.connection.commit()
        with self.assertRaises(AuthenticationError):
            validate_session(self.user_id, result.session_version)

    def test_password_change(self):

        result = authenticate_user(self.username, self.PASSWORD)
        self.assertTrue(change_password(self.user_id, result.session_version, self.PASSWORD, self.NEW_PASSWORD))
        self.assertEqual(self.read_user()["session_version"], result.session_version + 1)
        self.assertEqual(self.audit_count(), 1)
        with self.assertRaises(AuthenticationError):
            validate_session(self.user_id, result.session_version)
        with self.assertRaises(AuthenticationError):
            authenticate_user(self.username, self.PASSWORD)
        self.assertTrue(authenticate_user(self.username, self.NEW_PASSWORD).has_full_access)

    def test_wrong_current_password(self):

        before = self.read_user()
        with self.assertRaises(AuthenticationError):
            change_password(self.user_id, before["session_version"], "incorrect", self.NEW_PASSWORD)
        self.assertEqual(self.read_user()["password_hash"], before["password_hash"])
        self.assertEqual(self.audit_count(), 0)

    def test_restricted_password_change(self):

        self.set_status("Active", verified=False)
        before = self.read_user()
        with self.assertRaises(AuthenticationError):
            change_password(self.user_id, before["session_version"], self.PASSWORD, self.NEW_PASSWORD)
        self.assertEqual(self.read_user()["password_hash"], before["password_hash"])

    def test_audit_failure_rolls_back_password_change(self):

        before = self.read_user()
        original_record = AuditLog.record

        def record_then_fail(*args, **kwargs):
            original_record(*args, **kwargs)
            raise RuntimeError("Intentional audit failure")

        with patch.object(AuditLog, "record", side_effect=record_then_fail):
            with self.assertRaisesRegex(RuntimeError, "Intentional audit failure"):
                change_password(self.user_id, before["session_version"], self.PASSWORD, self.NEW_PASSWORD)

        after = self.read_user()
        self.assertEqual(after["password_hash"], before["password_hash"])
        self.assertEqual(after["session_version"], before["session_version"])
        self.assertEqual(self.audit_count(), 0)


if __name__ == "__main__":
    unittest.main()
