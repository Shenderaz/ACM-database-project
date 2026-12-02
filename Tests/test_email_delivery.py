import os
import smtplib
import unittest
from unittest.mock import patch
from Logic import email_delivery as email


class EmailDeliveryTests(unittest.TestCase):
    def setUp(self):
        env = dict(ACM_TEST_MODE='0', EMAIL_ENABLED='1', SMTP_HOST='smtp.example.org',
                   SMTP_PORT='587', SMTP_USERNAME='user', SMTP_PASSWORD='secret',
                   SMTP_SECURITY='STARTTLS', EMAIL_FROM_ADDRESS='acm@example.org',
                   APP_BASE_URL='https://acm.example.org')
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, env, clear=True).start()
        self.smtp = patch.object(email.smtplib, 'SMTP').start()
        self.tls = patch.object(email.smtplib, 'SMTP_SSL').start()
        self.smtp.return_value.send_message.return_value = {}
        self.tls.return_value.send_message.return_value = {}

    def send(self):
        return email.send_email('recipient@example.org', 'Subject', 'Body')

    def test_test_mode(self):
        os.environ['ACM_TEST_MODE'] = '1'
        self.assertEqual(self.send().error_code, 'TestMode')
        self.smtp.assert_not_called()
        self.tls.assert_not_called()

    def test_disabled(self):
        os.environ['EMAIL_ENABLED'] = '0'
        self.assertEqual(self.send().error_code, 'Disabled')
        self.smtp.assert_not_called()

    def test_starttls(self):
        self.assertTrue(self.send().sent)
        c = self.smtp.return_value
        self.assertEqual([x[0] for x in c.method_calls], ['ehlo','starttls','ehlo','login','send_message','quit'])

    def test_tls(self):
        os.environ['SMTP_SECURITY'] = 'TLS'
        self.assertTrue(self.send().sent)
        self.tls.assert_called_once()
        self.smtp.assert_not_called()

    def test_invalid_config(self):
        os.environ['SMTP_SECURITY'] = 'NONE'
        self.assertEqual(self.send().error_code, 'ConfigurationError')
        self.smtp.assert_not_called()

    def test_invalid_test_flag(self):
        os.environ['ACM_TEST_MODE'] = 'yes'
        self.assertEqual(self.send().error_code, 'ConfigurationError')
        self.smtp.assert_not_called()

    def test_tls_failure(self):
        self.smtp.return_value.starttls.side_effect = smtplib.SMTPException('secret')
        result = self.send()
        self.assertEqual(result.error_code, 'TransportError')
        self.assertNotIn('secret', repr(result))
        self.smtp.return_value.login.assert_not_called()
        self.smtp.return_value.send_message.assert_not_called()

    def test_auth_failure(self):
        self.smtp.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b'secret')
        self.assertEqual(self.send().error_code, 'AuthenticationFailed')

    def test_recipient_refusal(self):
        self.smtp.return_value.send_message.return_value = {'recipient@example.org': (550, b'no')}
        self.assertEqual(self.send().error_code, 'RecipientRejected')

    def test_quit_failure_after_acceptance(self):
        self.smtp.return_value.quit.side_effect = OSError()
        self.assertTrue(self.send().sent)

    def test_header_injection(self):
        with self.assertRaises(ValueError):
            email.send_email('recipient@example.org', 'Hi\nBcc: x@example.org', 'Body')
        with self.assertRaises(ValueError):
            email.send_email('x@example.org\nBcc: y@example.org', 'Hi', 'Body')
        self.smtp.assert_not_called()

    def test_verification(self):
        url = 'https://acm.example.org/verify?token=synthetic'
        self.assertTrue(email.send_verification_email('recipient@example.org', url).sent)
        msg = self.smtp.return_value.send_message.call_args.args[0]
        self.assertIn(url, msg.get_content())

    def test_reset(self):
        self.assertTrue(email.send_password_reset_email('recipient@example.org', 'https://acm.example.org/reset?token=synthetic').sent)

    def test_untrusted_links(self):
        for url in ('http://acm.example.org/reset', 'https://evil.example.org/reset', 'https://acm.example.org@evil.example.org/reset'):
            with self.subTest(url=url), self.assertRaises(email.EmailConfigurationError):
                email.send_password_reset_email('recipient@example.org', url)
        self.smtp.assert_not_called()

    def test_decision(self):
        self.assertTrue(email.send_application_decision_email('recipient@example.org', True).sent)

    def test_notification(self):
        self.assertTrue(email.send_notification_email('recipient@example.org', 'Notice', 'Message').sent)

    def test_config_repr(self):
        self.assertNotIn('secret', repr(email.get_email_config()))


if __name__ == '__main__':
    unittest.main()
