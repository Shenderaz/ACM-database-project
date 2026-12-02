"""Focused Logic tests; no database or SMTP connection required."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

from Logic import notification_management as nm
from Logic.logic_utils import AuthenticationError, NotFoundError, ValidationError
from Logic.email_delivery import EmailDeliveryResult


class NotificationManagementTests(unittest.TestCase):
    def setUp(self):
        self.connection = Mock(in_transaction=True)
        self.events = []
        self.active = False
        @contextmanager
        def transaction():
            self.active = True
            self.events.append('begin')
            try:
                yield self.connection
            except BaseException:
                self.events.append('rollback')
                raise
            else:
                self.events.append('commit')
            finally:
                self.active = False
        self.mock('logic_transaction', side_effect=transaction)
        self.mock('User.get_by_id')
        self.session = self.mock('validate_session', return_value=SimpleNamespace(has_full_access=True))

    def mock(self, name, **kwargs):
        p = patch.object(nm, name, **kwargs) if '.' not in name else patch.object(getattr(nm, name.split('.')[0]), name.split('.')[1], **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_list_owned(self):
        m = self.mock('Notification.get_user_notifications', return_value=[{'id': 3}])
        self.assertEqual(nm.get_my_notifications(7, 2, limit=10), [{'id': 3}])
        m.assert_called_once_with(7, unread_only=False, notification_type=None, event_id=None, limit=10, offset=0, connection=self.connection)
        self.session.assert_called_once_with(7, 2, connection=self.connection)

    def test_restricted_session(self):
        self.session.return_value.has_full_access = False
        m = self.mock('Notification.count_unread_notifications')
        with self.assertRaises(AuthenticationError):
            nm.count_my_unread_notifications(7, 2)
        m.assert_not_called()

    def test_invalid_session(self):
        self.session.side_effect = AuthenticationError('Invalid session')
        m = self.mock('Notification.mark_all_as_read')
        with self.assertRaises(AuthenticationError):
            nm.mark_all_my_notifications_as_read(7, 2)
        m.assert_not_called()

    def test_missing_or_foreign_notification(self):
        m = self.mock('Notification.get_by_id', return_value=None)
        with self.assertRaises(NotFoundError):
            nm.get_my_notification(7, 2, 3)
        m.assert_called_once_with(3, 7, connection=self.connection)

    def test_read_status(self):
        for status, method in [(True, 'mark_as_read'), (False, 'mark_as_unread')]:
            with patch.object(nm.Notification, method, return_value=True) as m:
                self.assertTrue(nm.set_my_notification_read(7, 2, 3, status))
                m.assert_called_once_with(3, 7, connection=self.connection)

    def test_foreign_read_update(self):
        self.mock('Notification.mark_as_read', return_value=False)
        with self.assertRaises(NotFoundError):
            nm.mark_my_notification_as_read(7, 2, 3)
        self.assertIn('rollback', self.events)

    def test_count_and_mark_all(self):
        for method, function in [('count_unread_notifications', nm.count_my_unread_notifications), ('mark_all_as_read', nm.mark_all_my_notifications_as_read)]:
            with patch.object(nm.Notification, method, return_value=4) as m:
                self.assertEqual(function(7, 2), 4)
                m.assert_called_once_with(7, connection=self.connection)

    def test_interest_separate_from_consent(self):
        m = self.mock('UserEventPreferences.add_interest', return_value=True)
        s = self.mock('UserEventPreferences.set_notification_preference', return_value=True)
        nm.add_my_event_interest(7, 2, 5)
        s.assert_not_called()
        m.assert_called_once_with(7, 5, connection=self.connection)
        nm.set_my_event_subscription(7, 2, 5, False)
        s.assert_called_once_with(7, 5, False, connection=self.connection)

    def test_validation_translation(self):
        self.mock('UserEventPreferences.set_notification_preference', side_effect=ValueError('Invalid category'))
        with self.assertRaises(ValidationError):
            nm.set_my_event_subscription(7, 2, 5, True)
        self.assertIn('rollback', self.events)

    def test_create_and_sms_rejection(self):
        m = self.mock('Notification.create', return_value=9)
        self.assertEqual(nm.create_notification(7, 'Title', 'Message'), 9)
        m.assert_called_once_with(7, 'Title', 'Message', 'System', None, ('InApp', 'Email'), connection=self.connection)
        with self.assertRaises(ValidationError):
            nm.create_notification(7, 'Title', 'Message', channels=('SMS',))
        self.assertEqual(m.call_count, 1)

    def test_shared_transaction(self):
        self.mock('Notification.create', return_value=9)
        nm.create_notification(7, 'Title', 'Message', connection=self.connection)
        self.assertEqual(self.events, [])

    def worker(self, result, valid=True):
        self.mock('get_email_config')
        self.mock('Notification.get_eligible_deliveries', return_value=[{'id': 9}])
        self.mock('Notification.claim_delivery', return_value=SimpleNamespace(id=9, channel='Email', claim_token='secret', recipient='test@example.org', title='Title', message='Message'))
        self.mock('Notification.validate_delivery_claim', return_value=valid)
        def send(*args):
            self.assertFalse(self.active)
            self.assertEqual(self.events, ['begin','commit','begin','commit'])
            return result
        sender = self.mock('send_notification_email', side_effect=send)
        sent = self.mock('Notification.mark_delivery_sent', return_value=True)
        failed = self.mock('Notification.mark_delivery_failed', return_value=True)
        with patch.dict(nm.os.environ, {'ACM_TEST_MODE':'0','EMAIL_ENABLED':'1'}):
            counts = nm.process_email_deliveries()
        return counts, sender, sent, failed

    def test_worker_success(self):
        counts, sender, sent, failed = self.worker(EmailDeliveryResult('Sent'))
        self.assertEqual(counts['sent'], 1)
        sender.assert_called_once()
        sent.assert_called_once_with(9, 'secret', self.connection)
        failed.assert_not_called()

    def test_worker_failure_no_retry(self):
        counts, _, sent, failed = self.worker(EmailDeliveryResult('Failed','TransportError'))
        self.assertEqual(counts['failed'], 1)
        sent.assert_not_called()
        failed.assert_called_once_with(9, 'secret', 'UnknownError', self.connection, retryable=False)

    def test_worker_invalid_claim(self):
        counts, sender, sent, failed = self.worker(EmailDeliveryResult('Sent'), valid=False)
        self.assertEqual(counts['skipped'], 1)
        sender.assert_not_called()
        sent.assert_not_called()
        failed.assert_not_called()

    def test_worker_disabled(self):
        m = self.mock('Notification.get_eligible_deliveries')
        for env in [{'ACM_TEST_MODE':'1','EMAIL_ENABLED':'1'}, {'ACM_TEST_MODE':'0','EMAIL_ENABLED':'0'}]:
            with patch.dict(nm.os.environ, env):
                self.assertEqual(sum(nm.process_email_deliveries().values()), 0)
        m.assert_not_called()

    def test_abandoned_email_only(self):
        self.mock('Notification.get_abandoned_deliveries', return_value=[{'id':9,'channel':'Email'},{'id':10,'channel':'SMS'}])
        m = self.mock('Notification.recover_abandoned_delivery', return_value=True)
        self.assertEqual(nm.recover_abandoned_email_deliveries(), 1)
        m.assert_called_once_with(9, self.connection, retryable=False)


if __name__ == '__main__':
    unittest.main()
