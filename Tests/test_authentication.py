import unittest
from dataclasses import FrozenInstanceError, asdict
from unittest.mock import Mock, patch

from Logic import authentication as auth
from Logic.logic_utils import AccountAccessDenied, AuthenticationError, ValidationError


# ============================================================
# PASSWORD TESTS
# ============================================================

class TestPasswords(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.password = "ACM-Test-Password-2026"
        cls.password_hash = auth.hash_password(cls.password)

    def test_password_boundaries(self):
        for length in (15, 128):
            with self.subTest(length=length):
                self.assertEqual(auth.validate_password("a" * length), "a" * length)

    def test_invalid_passwords(self):
        for value in (None, 123, "", "a" * 14, "a" * 129, " " * 15, "\ud800" * 15):
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    auth.validate_password(value)

    def test_password_preserves_whitespace(self):
        value = "  valid password  "
        self.assertEqual(auth.validate_password(value), value)

    def test_hash_and_verification(self):
        self.assertTrue(self.password_hash.startswith(auth.PASSWORD_HASH_METHOD + "$"))
        self.assertTrue(auth.verify_password(self.password, self.password_hash))
        self.assertFalse(auth.verify_password("wrong", self.password_hash))

    def test_unique_salts(self):
        self.assertNotEqual(auth.hash_password(self.password), self.password_hash)

    def test_invalid_hashes(self):
        for value in (None, 123, "", "invalid", "scrypt:1:1:1$salt$" + "a" * 128):
            with self.subTest(value=value):
                self.assertFalse(auth.verify_password(self.password, value))

    def test_invalid_verification_passwords(self):
        for value in (None, 123, "", "a" * 129, "\ud800"):
            with self.subTest(value=repr(value)):
                self.assertFalse(auth.verify_password(value, self.password_hash))


# ============================================================
# AUTHENTICATION AND SESSION UNIT TESTS
# ============================================================

class TestAuthentication(unittest.TestCase):

    def setUp(self):
        self.record = dict(id=42, username="test_user", email="test@example.invalid",
                           password_hash="stored_hash", session_version=3,
                           account_status="Active", email_verified_at="verified")
        self.connection = Mock()
        for name in ("get_for_authentication", "get_by_id", "update_last_login",
                     "get_password_hash", "update_password_hash"):
            patcher = patch.object(auth.User, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.get_for_authentication.return_value = self.record.copy()
        self.get_by_id.return_value = self.record.copy()
        self.get_password_hash.return_value = "stored_hash"
        self.update_last_login.return_value = True
        self.update_password_hash.return_value = True
        for name, value in (("verify_password", True), ("hash_password", "new_hash"),
                            ("_dummy_password_hash", "dummy_hash")):
            patcher = patch.object(auth, name, return_value=value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        patcher = patch("Logic.logic_utils.get_connection", return_value=self.connection)
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(auth.AuditLog, "record")
        self.audit = patcher.start()
        self.addCleanup(patcher.stop)

    def login(self, identifier="test_user"):
        return auth.authenticate_user(identifier, "old password value")

    def change(self):
        return auth.change_password(42, 3, "old password value", "new password value")

    def test_successful_login(self):
        result = self.login()
        self.assertTrue(result.has_full_access)
        self.assertEqual(asdict(result), dict(user_id=42, session_version=3,
                         account_status="Active", email_verified=True))
        self.get_by_id.assert_called_once_with(42, connection=self.connection, for_update=True)
        self.update_last_login.assert_called_once_with(42, expected_session_version=3,
                                                      connection=self.connection)
        self.connection.commit.assert_called_once_with()
        self.connection.close.assert_called_once_with()
        with self.assertRaises(FrozenInstanceError):
            result.user_id = 43

    def test_email_login(self):
        self.login("test@example.invalid")
        self.get_for_authentication.assert_called_once_with("test@example.invalid")

    def test_missing_account(self):
        self.get_for_authentication.return_value = None
        with self.assertRaisesRegex(AuthenticationError, "Invalid username or password"):
            self.login()
        self.verify_password.assert_called_once_with("old password value", "dummy_hash")
        self.connect.assert_not_called()

    def test_wrong_password(self):
        self.verify_password.return_value = False
        with self.assertRaises(AuthenticationError):
            self.login()
        self.connect.assert_not_called()

    def test_invalid_login_inputs(self):
        for identifier, password in ((None, "valid"), (" ", "valid"), ("a" * 256, "valid"),
                                     ("test", None), ("test", ""), ("test", "a" * 129)):
            with self.subTest(identifier=identifier, password=password):
                with self.assertRaises(AuthenticationError):
                    auth.authenticate_user(identifier, password)
        self.get_for_authentication.assert_not_called()

    def test_pending_login(self):
        self.get_by_id.return_value["account_status"] = "Pending"
        self.assertFalse(self.login().has_full_access)
        self.update_last_login.assert_not_called()

    def test_unverified_login(self):
        self.get_by_id.return_value["email_verified_at"] = None
        self.assertFalse(self.login().has_full_access)

    def test_ineligible_or_changed_account(self):
        for changes in (dict(account_status="Suspended"), dict(account_status="Rejected"),
                        dict(account_status="Disabled"), dict(session_version=4),
                        dict(username="changed"), dict(email="changed@example.invalid")):
            with self.subTest(changes=changes):
                self.get_by_id.return_value = dict(self.record, **changes)
                with self.assertRaises(AuthenticationError):
                    self.login()
        self.connection.commit.assert_not_called()
        self.update_last_login.assert_not_called()
        self.assertEqual(self.connection.rollback.call_count, 6)

    def test_restricted_login_status(self):
        for status in ("Suspended", "Disabled"):
            with self.subTest(status=status):
                self.get_by_id.return_value = dict(self.record, account_status=status)
                with self.assertRaises(AccountAccessDenied) as error:
                    self.login()
                self.assertEqual(error.exception.account_status, status)
        self.update_last_login.assert_not_called()

    def test_restricted_wrong_password_stays_generic(self):
        self.get_for_authentication.return_value = dict(self.record, account_status="Suspended")
        self.verify_password.return_value = False
        with self.assertRaises(AuthenticationError) as error:
            self.login()
        self.assertIs(type(error.exception), AuthenticationError)

    def test_recent_restricted_session(self):
        for status in ("Suspended", "Disabled"):
            self.get_by_id.return_value = dict(self.record, account_status=status, session_version=4)
            with self.assertRaises(AccountAccessDenied) as error:
                auth.validate_session(42, 3)
            self.assertEqual(error.exception.account_status, status)
            with self.assertRaises(AuthenticationError) as stale:
                auth.validate_session(42, 2)
            self.assertIs(type(stale.exception), AuthenticationError)

    def test_deleted_account_during_login(self):
        self.get_by_id.return_value = None
        with self.assertRaises(AuthenticationError):
            self.login()
        self.connection.rollback.assert_called_once_with()

    def test_last_login_update_failure(self):
        self.update_last_login.return_value = False
        with self.assertRaises(AuthenticationError):
            self.login()
        self.connection.rollback.assert_called_once_with()

    def test_valid_session(self):
        self.assertTrue(auth.validate_session(42, 3, self.connection).has_full_access)
        self.get_by_id.assert_called_once_with(42, connection=self.connection)

    def test_restricted_sessions(self):
        for changes in (dict(account_status="Pending"), dict(email_verified_at=None)):
            self.get_by_id.return_value = dict(self.record, **changes)
            self.assertFalse(auth.validate_session(42, 3).has_full_access)

    def test_invalid_session_inputs(self):
        for user_id, version in ((True, 3), (0, 3), (2147483648, 3), (42, False),
                                 (42, 0), (42, 4294967296), ("42", 3)):
            with self.assertRaises(AuthenticationError):
                auth.validate_session(user_id, version)
        self.get_by_id.assert_not_called()

    def test_invalid_session_records(self):
        for record in (None, dict(self.record, session_version=4),
                       dict(self.record, account_status="Disabled"),
                       dict(self.record, account_status="Rejected"),
                       dict(self.record, account_status="Suspended")):
            self.get_by_id.return_value = record
            with self.assertRaises(AuthenticationError):
                auth.validate_session(42, 3)

    def test_password_change(self):
        self.assertTrue(self.change())
        self.update_password_hash.assert_called_once_with(42, "new_hash", connection=self.connection)
        self.audit.assert_called_once_with(action=auth.AuditAction.PASSWORD_CHANGED,
            entity_type=auth.AuditEntity.USER, connection=self.connection,
            performed_by=42, target_user_id=42, entity_id=42)
        self.connection.commit.assert_called_once_with()

    def test_wrong_current_password(self):
        self.verify_password.return_value = False
        with self.assertRaises(AuthenticationError):
            self.change()
        self.update_password_hash.assert_not_called()

    def test_reused_password(self):
        with self.assertRaises(ValidationError):
            auth.change_password(42, 3, "old password value", "old password value")
        self.update_password_hash.assert_not_called()

    def test_weak_new_password(self):
        with self.assertRaises(ValidationError):
            auth.change_password(42, 3, "old password value", "short")
        self.update_password_hash.assert_not_called()

    def test_restricted_password_change(self):
        self.get_by_id.return_value["email_verified_at"] = None
        with self.assertRaises(AuthenticationError):
            self.change()
        self.update_password_hash.assert_not_called()

    def test_concurrent_session_change(self):
        self.get_by_id.side_effect = [self.record, dict(self.record, session_version=4)]
        with self.assertRaises(AuthenticationError):
            self.change()
        self.update_password_hash.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_concurrent_password_change(self):
        self.get_password_hash.side_effect = ["stored_hash", "changed_hash"]
        with self.assertRaises(AuthenticationError):
            self.change()
        self.update_password_hash.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_password_update_failure(self):
        self.update_password_hash.return_value = False
        with self.assertRaises(AuthenticationError):
            self.change()
        self.audit.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_audit_failure_rolls_back(self):
        self.audit.side_effect = RuntimeError("Audit failure")
        with self.assertRaisesRegex(RuntimeError, "Audit failure"):
            self.change()
        self.connection.rollback.assert_called_once_with()
        self.connection.commit.assert_not_called()
        self.connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
