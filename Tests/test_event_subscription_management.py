"""Authenticated subscription Logic tests without MySQL or SMTP."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from Logic import notification_management as nm
from Logic.logic_utils import AuthenticationError, NotFoundError, ValidationError


class TestEventSubscriptionManagement(unittest.TestCase):
    def setUp(self):
        self.connection = Mock(in_transaction=True)
        self.events = []
        @contextmanager
        def transaction():
            self.events.append('begin')
            try:
                yield self.connection
            except BaseException:
                self.events.append('rollback')
                raise
            else:
                self.events.append('commit')
        self.start(nm, 'logic_transaction', side_effect=transaction)
        self.lock = self.start(nm.User, 'get_by_id')
        self.session = self.start(nm, 'validate_session', return_value=SimpleNamespace(has_full_access=True))

    def start(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def operations(self):
        return [(nm.get_my_event_subscriptions, 'get_by_user_id', ()),
                (nm.get_my_individual_event_subscription, 'get_subscription_state', (42,)),
                (nm.set_my_individual_event_subscription, 'set_subscription', (42, False)),
                (nm.reset_my_individual_event_subscription, 'remove_override', (42,))]

    def test_owned_operations(self):
        for function, method, args in self.operations():
            with self.subTest(method=method), patch.object(nm.UserEventSubscription, method, return_value={'event_id':42}) as m:
                self.assertEqual(function(7, 2, *args), m.return_value)
                m.assert_called_once_with(7, *args, connection=self.connection)
        self.assertEqual(self.events, ['begin','commit'] * 4)
        self.lock.assert_called_with(7, connection=self.connection, for_update=True)
        self.session.assert_called_with(7, 2, connection=self.connection)

    def test_restricted_and_invalid_sessions(self):
        for invalid in (False, True):
            self.session.return_value.has_full_access = False
            self.session.side_effect = AuthenticationError('Invalid session') if invalid else None
            for function, method, args in self.operations():
                with self.subTest(method=method, invalid=invalid), patch.object(nm.UserEventSubscription, method) as m:
                    with self.assertRaises(AuthenticationError):
                        function(7, 2, *args)
                    m.assert_not_called()

    def test_missing_event(self):
        for function, method, args in self.operations()[1:]:
            kwargs = {'return_value':None} if method == 'get_subscription_state' else {'side_effect':ValueError('Event not found.')}
            with self.subTest(method=method), patch.object(nm.UserEventSubscription, method, **kwargs):
                with self.assertRaises(NotFoundError):
                    function(7, 2, *args)
        self.assertEqual(self.events, ['begin','rollback'] * 3)

    def test_invalid_inputs(self):
        with patch.object(nm.UserEventSubscription, 'set_subscription') as m:
            for event_id, enabled in ((0, True), (42, 'invalid')):
                with self.assertRaises(ValidationError):
                    nm.set_my_individual_event_subscription(7, 2, event_id, enabled)
            m.assert_not_called()
        self.assertEqual(self.events, ['begin','rollback'] * 2)

    def test_model_failure_rolls_back(self):
        with patch.object(nm.UserEventSubscription, 'set_subscription', side_effect=RuntimeError('write failed')):
            with self.assertRaises(RuntimeError):
                nm.set_my_individual_event_subscription(7, 2, 42, True)
        self.assertEqual(self.events, ['begin','rollback'])
