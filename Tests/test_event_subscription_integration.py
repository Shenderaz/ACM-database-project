"""MySQL subscription tests using existing guarded rollback-only fixtures."""
from Tests.test_notification_integration import NotificationIntegrationTestBase
from Model.user_event_subscription_model import UserEventSubscription as S
from Model.user_event_preferences_model import UserEventPreferences as P
from Model.notification_model import Notification


class TestEventSubscriptionIntegration(NotificationIntegrationTestBase):
    def state(self, event, user=None):
        return S.get_subscription_state(self.user_id if user is None else user, event, connection=self.connection)

    def override(self, event, enabled):
        return S.set_subscription(self.user_id, event, enabled, connection=self.connection)

    def category(self, category, enabled):
        P.set_notification_preference(self.user_id, category, enabled, connection=self.connection)

    def notify(self, event, user=None):
        return self.create_notification(user_id=user, channels=('InApp','Email'), notification_type='Events', event_id=event)

    def delivery(self, event, user=None):
        notification = self.notify(event, user)
        self.assertIsNotNone(notification)
        rows = Notification.get_notification_deliveries(notification, self.user_id if user is None else user, connection=self.connection)
        self.assertEqual(len(rows), 1)
        return notification, rows[0]['id']

    def test_precedence(self):
        category, event = self.create_event(opt_in=False)
        self.assertFalse(self.state(event)['notify_enabled'])
        self.assertIsNone(self.notify(event))
        self.assertTrue(self.override(event, True)['notify_enabled'])
        self.assertIsNotNone(self.notify(event))
        self.category(category, False)
        self.assertTrue(self.state(event)['notify_enabled'])
        self.category(category, True)
        self.assertFalse(self.override(event, False)['notify_enabled'])
        self.assertIsNone(self.notify(event))
        state = S.remove_override(self.user_id, event, connection=self.connection)
        self.assertIsNone(state['override_enabled'])
        self.assertTrue(state['notify_enabled'])
        self.assertIsNotNone(self.notify(event))
        self.category(category, False)
        self.assertFalse(self.state(event)['notify_enabled'])
        self.assertIsNone(self.notify(event))

    def test_master_preference_wins(self):
        _, event = self.create_event()
        self.override(event, True)
        self.cursor.execute('UPDATE user_preferences SET event_notifications=FALSE WHERE user_id=%s', (self.user_id,))
        state = self.state(event)
        self.assertTrue(state['subscribed'])
        self.assertFalse(state['notify_enabled'])
        self.assertIsNone(self.notify(event))

    def test_category_removal_preserves_explicit_override(self):
        category, event = self.create_event()
        self.cursor.execute('INSERT INTO events (type_id, location, event_date) VALUES (%s,%s,UTC_DATE())', (category,'Sibling event'))
        sibling = self.cursor.lastrowid
        self.override(event, True)
        _, explicit = self.delivery(event)
        _, inherited = self.delivery(sibling)
        for remove in (False, True):
            if remove:
                P.remove_interest(self.user_id, category, connection=self.connection)
            else:
                self.category(category, False)
            self.assertEqual(self.get_delivery(explicit)['delivery_status'], 'Pending')
            self.assertEqual(self.get_delivery(inherited)['delivery_status'], 'Cancelled')
            self.assertIsNotNone(self.notify(event))
            self.assertIsNone(self.notify(sibling))

    def test_cancel_scope_and_history(self):
        _, event = self.create_event()
        _, other_event = self.create_event()
        S.set_subscription(self.other_user_id, event, True, connection=self.connection)
        _, other_user_delivery = self.delivery(event, self.other_user_id)
        _, unrelated = self.delivery(other_event)
        notification, pending = self.delivery(event)
        _, processing = self.delivery(event)
        claim = self.claim_delivery(processing)
        _, sent = self.delivery(event)
        Notification.mark_delivery_sent(sent, self.claim_delivery(sent).claim_token, connection=self.connection)
        _, retry = self.delivery(event)
        Notification.mark_delivery_failed(retry, self.claim_delivery(retry).claim_token, 'ProviderUnavailable', connection=self.connection, retryable=True)
        self.override(event, False)
        for delivery in (pending, processing, retry):
            self.assertEqual(self.get_delivery(delivery)['delivery_status'], 'Cancelled')
        self.assertEqual(self.get_delivery(sent)['delivery_status'], 'Sent')
        self.assertEqual(self.get_delivery(unrelated)['delivery_status'], 'Pending')
        self.assertEqual(self.get_delivery(other_user_delivery, self.other_user_id)['delivery_status'], 'Pending')
        self.assertTrue(self.state(event, self.other_user_id)['notify_enabled'])
        self.assertIsNotNone(Notification.get_by_id(notification, self.user_id, connection=self.connection))
        self.assertFalse(Notification.validate_delivery_claim(processing, claim.claim_token, claim.recipient, connection=self.connection))
        self.override(event, True)
        self.assertIsNone(Notification.claim_delivery(pending, connection=self.connection))

    def test_reset_cancels_and_rolls_back(self):
        _, event = self.create_event(opt_in=False)
        self.override(event, True)
        _, delivery = self.delivery(event)
        self.cursor.execute('SAVEPOINT subscription_reset')
        state = S.remove_override(self.user_id, event, connection=self.connection)
        self.assertIsNone(state['override_enabled'])
        self.assertFalse(state['notify_enabled'])
        self.assertEqual(self.get_delivery(delivery)['delivery_status'], 'Cancelled')
        self.cursor.execute('ROLLBACK TO SAVEPOINT subscription_reset')
        self.assertIs(self.state(event)['override_enabled'], True)
        self.assertEqual(self.get_delivery(delivery)['delivery_status'], 'Pending')
        self.cursor.execute('RELEASE SAVEPOINT subscription_reset')
