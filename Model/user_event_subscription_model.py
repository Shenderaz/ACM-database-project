"""Individual event notification subscription overrides."""
from Model.user_model import User, user_cursor
from Model.notification_model import Notification


class UserEventSubscription:
    """Trusted persistence operations; caller enforces authorization."""

    @staticmethod
    def validate_event_id(event_id):
        if type(event_id) is not int or not 1 <= event_id <= 2147483647:
            raise ValueError('Invalid event ID.')
        return event_id

    @staticmethod
    def _get_states(user_id, event_id=None, connection=None, lock=False):
        User.validate_user_id(user_id)
        query = '''SELECT e.id AS event_id, e.type_id AS event_type_id,
            e.location, e.event_date, e.status, t.name AS type_name,
            es.notify_enabled AS override_enabled,
            COALESCE(ep.notify_enabled, FALSE) AS category_enabled,
            COALESCE(es.notify_enabled, ep.notify_enabled, FALSE) AS subscribed,
            COALESCE(p.event_notifications, FALSE) AS master_enabled,
            (u.account_status = 'Active' AND
             COALESCE(p.event_notifications, FALSE) AND
             COALESCE(es.notify_enabled, ep.notify_enabled, FALSE)) AS notify_enabled
            FROM users u CROSS JOIN events e
            JOIN event_types t ON t.id = e.type_id
            LEFT JOIN user_preferences p ON p.user_id = u.id
            LEFT JOIN user_event_preferences ep
                ON ep.user_id = u.id AND ep.event_type_id = e.type_id
            LEFT JOIN user_event_subscriptions es
                ON es.user_id = u.id AND es.event_id = e.id
            WHERE u.id = %s'''
        params = [user_id]
        if event_id is not None:
            params.append(UserEventSubscription.validate_event_id(event_id))
            query += ' AND e.id = %s'
        query += ' ORDER BY e.event_date DESC, e.id DESC'
        if lock:
            Notification._require_transaction(connection)
            query += ' FOR SHARE'
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
        for row in rows:
            override = row['override_enabled']
            row['override_enabled'] = None if override is None else bool(override)
            row['subscription_source'] = 'category' if override is None else 'individual'
            for key in ('category_enabled', 'subscribed', 'master_enabled', 'notify_enabled'):
                row[key] = bool(row[key])
        return rows

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return page-ready states, including inherited subscriptions."""
        return UserEventSubscription._get_states(user_id, connection=connection)

    @staticmethod
    def get_subscription_state(user_id, event_id, connection=None):
        UserEventSubscription.validate_event_id(event_id)
        rows = UserEventSubscription._get_states(user_id, event_id, connection)
        return rows[0] if rows else None

    @staticmethod
    def is_notification_enabled(user_id, event_id, connection=None):
        state = UserEventSubscription.get_subscription_state(user_id, event_id, connection)
        return bool(state and state['notify_enabled'])

    @staticmethod
    def _lock_subscription_context(user_id, event_id, connection):
        User.validate_user_id(user_id)
        UserEventSubscription.validate_event_id(event_id)
        Notification._require_transaction(connection)
        with user_cursor(connection=connection, dictionary=True) as cursor:
            context = Notification._lock_recipient_context(cursor, user_id)
            if context is None:
                raise ValueError('User not found.')
            cursor.execute('SELECT id FROM events WHERE id = %s FOR SHARE', (event_id,))
            if cursor.fetchone() is None:
                raise ValueError('Event not found.')

    @staticmethod
    def _cancel_event_deliveries(user_id, event_id, connection):
        return Notification.cancel_user_deliveries(
            user_id, connection, event_id=event_id,
            error_code='EventSubscriptionDisabled')

    @staticmethod
    def _change_override(user_id, event_id, notify_enabled, connection):
        UserEventSubscription._lock_subscription_context(user_id, event_id, connection)
        with user_cursor(connection=connection, write=True) as cursor:
            if notify_enabled is None:
                cursor.execute('''DELETE FROM user_event_subscriptions
                    WHERE user_id = %s AND event_id = %s''', (user_id, event_id))
            else:
                cursor.execute('''INSERT INTO user_event_subscriptions
                    (user_id, event_id, notify_enabled) VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE notify_enabled = %s''',
                    (user_id, event_id, notify_enabled, notify_enabled))
        state = UserEventSubscription._get_states(user_id, event_id, connection, lock=True)[0]
        if not state['subscribed']:
            UserEventSubscription._cancel_event_deliveries(user_id, event_id, connection)
        return state

    @staticmethod
    def set_subscription(user_id, event_id, notify_enabled, connection):
        notify_enabled = Notification.validate_boolean(notify_enabled, 'Notify enabled')
        return UserEventSubscription._change_override(user_id, event_id, notify_enabled, connection)

    @staticmethod
    def remove_override(user_id, event_id, connection):
        return UserEventSubscription._change_override(user_id, event_id, None, connection)
