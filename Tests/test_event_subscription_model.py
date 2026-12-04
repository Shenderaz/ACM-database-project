"""Focused individual subscription Model tests (no database)."""
import unittest
from unittest.mock import Mock, patch
from Model.user_event_subscription_model import UserEventSubscription as S
from Model.notification_model import Notification


class TestEventSubscriptionModel(unittest.TestCase):
    def test_invalid_event_ids(self):
        for value in (None, True, False, 0, -1, 2147483648, '42', 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                S.validate_event_id(value)

    def test_valid_event_ids(self):
        for value in (1, 42, 2147483647):
            self.assertEqual(S.validate_event_id(value), value)

    def test_transaction_required(self):
        for connection in (None, Mock(in_transaction=False)):
            with self.subTest(connection=connection), self.assertRaises(RuntimeError):
                S._lock_subscription_context(7, 42, connection)

    def test_invalid_boolean(self):
        with patch.object(S, '_change_override') as change:
            with self.assertRaises(ValueError):
                S.set_subscription(7, 42, 'invalid', Mock())
            change.assert_not_called()

    def test_reset_delegates_none(self):
        connection = Mock()
        with patch.object(S, '_change_override') as change:
            self.assertIs(S.remove_override(7, 42, connection), change.return_value)
            change.assert_called_once_with(7, 42, None, connection)

    def test_state_normalization(self):
        with patch('Model.user_event_subscription_model.user_cursor') as factory:
            cursor = factory.return_value.__enter__.return_value
            cursor.fetchall.return_value = [dict(override_enabled=v, category_enabled=1,
                subscribed=int(v != 0), master_enabled=1, notify_enabled=int(v != 0))
                for v in (None, 0, 1)]
            rows = S.get_by_user_id(7)
            self.assertEqual([r['subscription_source'] for r in rows], ['category','individual','individual'])
            for row, expected in zip(rows, (None, False, True)):
                self.assertIs(row['override_enabled'], expected)
                for key in ('category_enabled','subscribed','master_enabled','notify_enabled'):
                    self.assertIs(type(row[key]), bool)
            self.assertEqual(cursor.execute.call_args.args[1], (7,))

    def test_missing_state(self):
        with patch.object(S, '_get_states', return_value=[]):
            self.assertIsNone(S.get_subscription_state(7, 42))
            self.assertFalse(S.is_notification_enabled(7, 42))
