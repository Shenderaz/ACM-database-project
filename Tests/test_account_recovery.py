import unittest
from unittest.mock import Mock, patch
from Logic import account_recovery as recovery
from Logic.logic_utils import ValidationError, ConflictError, AuthenticationError


class TestAccountRecovery(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        self.account = dict(id=42, email='test@example.invalid', account_status='Active', session_version=3, email_verified_at=None)
        self.issued = Mock(token_type='EmailVerification', email=self.account['email'], raw_token='secret')
        for name in ('User', 'Token', 'AuditLog', 'Role', 'hash_password', 'validate_session', 'deliver_issued_token'):
            p = patch.object(recovery, name)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        p = patch('Logic.logic_utils.get_connection', return_value=self.connection)
        p.start(); self.addCleanup(p.stop)
        self.User.validate_email.return_value = self.account['email']
        self.User.get_by_email.return_value = self.account
        self.User.get_by_id.return_value = self.account
        self.Token.issue_email_verification.return_value = self.issued
        self.Token.issue_password_reset.return_value = self.issued
        self.Token.consume_password_reset.return_value = dict(user_id=42)
        self.Token.consume_email_verification.return_value = dict(user_id=42, email=self.account['email'])

    def test_reset_request_after_commit(self):
        self.deliver_issued_token.side_effect = lambda *a: self.connection.commit.assert_called_once_with()
        self.assertEqual(recovery.request_password_reset(self.account['email'], '/reset'), recovery.RESET_RESPONSE)
        self.deliver_issued_token.assert_called_once_with(self.issued, '/reset')

    def test_unknown_account(self):
        self.User.get_by_email.return_value = None
        self.assertEqual(recovery.request_password_reset('missing@example.invalid', '/reset'), recovery.RESET_RESPONSE)
        self.Token.issue_password_reset.assert_not_called()
        self.deliver_issued_token.assert_not_called()

    def test_ineligible_account(self):
        self.account['account_status'] = 'Pending'
        self.assertEqual(recovery.request_password_reset(self.account['email'], '/reset'), recovery.RESET_RESPONSE)
        self.Token.issue_password_reset.assert_not_called()

    def test_validation_non_consuming(self):
        self.assertTrue(recovery.validate_password_reset_token('token'))
        self.assertTrue(recovery.validate_email_verification_token('token'))
        self.Token.consume_password_reset.assert_not_called()
        self.Token.consume_email_verification.assert_not_called()

    def test_reset(self):
        self.assertTrue(recovery.complete_password_reset('token', 'new password value'))
        self.User.update_password_hash.assert_called_once_with(42, self.hash_password.return_value, connection=self.connection)
        self.connection.commit.assert_called_once_with()

    def test_replayed_reset(self):
        self.Token.consume_password_reset.return_value = None
        with self.assertRaises(ValidationError):
            recovery.complete_password_reset('token', 'new password value')
        self.User.update_password_hash.assert_not_called()
        self.connection.rollback.assert_called_once_with()

    def test_reset_update_failure(self):
        self.User.update_password_hash.return_value = False
        with self.assertRaises(ConflictError):
            recovery.complete_password_reset('token', 'new password value')
        self.connection.rollback.assert_called_once_with()

    def test_pending_resend(self):
        self.account['account_status'] = 'Pending'
        self.deliver_issued_token.side_effect = lambda *a: self.connection.commit.assert_called_once_with()
        recovery.resend_verification_email(42, 3, '/verify')
        self.Token.issue_email_verification.assert_called_once_with(42, connection=self.connection)

    def test_stale_session(self):
        with self.assertRaises(AuthenticationError):
            recovery.resend_verification_email(42, 2, '/verify')
        self.Token.issue_email_verification.assert_not_called()

    def test_verify(self):
        self.assertTrue(recovery.complete_email_verification('token'))
        self.User.verify_email.assert_called_once_with(42, self.account['email'], connection=self.connection)
        self.connection.commit.assert_called_once_with()

    def test_verify_audit_failure(self):
        self.AuditLog.record.side_effect = RuntimeError('audit failed')
        with self.assertRaises(RuntimeError):
            recovery.complete_email_verification('token')
        self.connection.rollback.assert_called_once_with()
        self.connection.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
