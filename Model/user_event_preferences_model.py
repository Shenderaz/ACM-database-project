from dataclasses import dataclass

from Model.user_model import User, user_cursor


# ============================================================
# USER EVENT PREFERENCES MODEL
# ============================================================

@dataclass
class UserEventPreferences:

    user_id: int
    event_type_id: int
    notify_enabled: bool = False

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_event_type_id(event_type_id):

        if type(event_type_id) is not int or event_type_id <= 0:
            raise ValueError(
                "Event type ID must be a positive integer."
            )

        return event_type_id

    @staticmethod
    def validate_notify_enabled(notify_enabled):

        if type(notify_enabled) not in (bool, int) or notify_enabled not in (0, 1):
            raise ValueError(
                "Notify enabled must be a boolean."
            )

        return bool(notify_enabled)

    # ========================================================
    # RETRIEVAL
    # ========================================================

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return all event types and their effective preferences."""

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute("""
                SELECT
                    t.id AS event_type_id,
                    t.name,
                    t.slug,
                    COALESCE(ep.notify_enabled, FALSE) AS notify_enabled,
                    (ep.user_id IS NOT NULL) AS interested,
                    ep.created_at,
                    (
                        u.account_status = 'Active'
                        AND COALESCE(up.event_notifications, FALSE) = TRUE
                        AND COALESCE(ep.notify_enabled, FALSE) = TRUE
                    ) AS notifications_enabled
                FROM users u
                CROSS JOIN event_types t
                LEFT JOIN user_preferences up
                    ON up.user_id = u.id
                LEFT JOIN user_event_preferences ep
                    ON ep.user_id = u.id
                    AND ep.event_type_id = t.id
                WHERE u.id = %s
                ORDER BY t.name, t.id
            """, (user_id,))

            return cursor.fetchall()

    @staticmethod
    def is_notification_enabled(
        user_id,
        event_type_id,
        connection=None
    ):
        """Check current stored consent for informational use only."""

        User.validate_user_id(user_id)
        UserEventPreferences.validate_event_type_id(event_type_id)

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT 1
                FROM users u
                JOIN user_preferences up
                    ON up.user_id = u.id
                JOIN event_types t
                    ON t.id = %s
                LEFT JOIN user_event_preferences ep
                    ON ep.user_id = u.id
                    AND ep.event_type_id = t.id
                WHERE u.id = %s
                    AND u.account_status = 'Active'
                    AND up.event_notifications = TRUE
                    AND COALESCE(ep.notify_enabled, FALSE) = TRUE
            """, (
                event_type_id,
                user_id
            ))

            return cursor.fetchone() is not None

    # ========================================================
    # PREFERENCE MANAGEMENT
    # ========================================================

    def save(self, connection=None):
        """Create or update the preference for this event type."""

        return self.set_notification_preference(
            self.user_id,
            self.event_type_id,
            self.notify_enabled,
            connection=connection
        )

    @staticmethod
    def set_notification_preference(
        user_id,
        event_type_id,
        notify_enabled,
        connection=None
    ):
        """
        Store a category preference and cancel outstanding deliveries
        for that category when disabled, in the same transaction,
        except for explicitly subscribed individual events.

        Setting either value records interest in the event type.
        The master event preference is not changed.
        Authorization of the caller belongs to the Logic layer.
        """

        User.validate_user_id(user_id)
        UserEventPreferences.validate_event_type_id(event_type_id)

        notify_enabled = UserEventPreferences.validate_notify_enabled(
            notify_enabled
        )

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, active_connection):

            UserEventPreferences._lock_preference_context(
                cursor,
                user_id,
                event_type_id
            )

            cursor.execute("""
                INSERT INTO user_event_preferences (
                    user_id,
                    event_type_id,
                    notify_enabled
                )
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    notify_enabled = %s
            """, (
                user_id,
                event_type_id,
                notify_enabled,
                notify_enabled
            ))

            if not notify_enabled:

                UserEventPreferences._cancel_category_deliveries(
                    cursor,
                    active_connection,
                    user_id,
                    event_type_id
                )

            return True

    @staticmethod
    def add_interest(user_id, event_type_id, connection=None):
        """Record interest without changing existing notification consent."""

        User.validate_user_id(user_id)
        UserEventPreferences.validate_event_type_id(event_type_id)

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            UserEventPreferences._lock_preference_context(
                cursor,
                user_id,
                event_type_id
            )

            cursor.execute("""
                INSERT INTO user_event_preferences (
                    user_id,
                    event_type_id,
                    notify_enabled
                )
                VALUES (%s, %s, FALSE)
                ON DUPLICATE KEY UPDATE
                    notify_enabled = notify_enabled
            """, (
                user_id,
                event_type_id
            ))

            return True

    @staticmethod
    def remove_interest(user_id, event_type_id, connection=None):
        """Remove interest and cancel deliveries without an enabled event override."""

        User.validate_user_id(user_id)
        UserEventPreferences.validate_event_type_id(event_type_id)

        with user_cursor(
            connection=connection,
            write=True,
            include_connection=True
        ) as (cursor, active_connection):

            UserEventPreferences._lock_preference_context(
                cursor,
                user_id,
                event_type_id
            )

            cursor.execute("""
                DELETE FROM user_event_preferences
                WHERE user_id = %s
                    AND event_type_id = %s
            """, (
                user_id,
                event_type_id
            ))

            UserEventPreferences._cancel_category_deliveries(
                cursor,
                active_connection,
                user_id,
                event_type_id
            )

            return True

    @staticmethod
    def get_interests(user_id, connection=None):
        """Return only event types in which the user expressed interest."""

        return [
            record
            for record in UserEventPreferences.get_by_user_id(
                user_id,
                connection=connection
            )
            if record["interested"]
        ]

    # ========================================================
    # INTERNAL TRANSACTION SUPPORT
    # ========================================================

    @staticmethod
    def _lock_preference_context(cursor, user_id, event_type_id):

        cursor.execute("""
            SELECT account_status
            FROM users
            WHERE id = %s
            FOR UPDATE
        """, (user_id,))

        account = cursor.fetchone()

        if account is None or account[0] != "Active":
            raise ValueError(
                "An active user account is required."
            )

        cursor.execute("""
            SELECT id
            FROM user_profiles
            WHERE user_id = %s
            FOR UPDATE
        """, (user_id,))

        if cursor.fetchone() is None:
            raise ValueError(
                "User profile does not exist."
            )

        cursor.execute("""
            SELECT id
            FROM user_preferences
            WHERE user_id = %s
            FOR UPDATE
        """, (user_id,))

        if cursor.fetchone() is None:
            raise ValueError(
                "User preferences do not exist."
            )

        cursor.execute("""
            SELECT id
            FROM event_types
            WHERE id = %s
            FOR SHARE
        """, (event_type_id,))

        if cursor.fetchone() is None:
            raise ValueError(
                "Event type does not exist."
            )

    @staticmethod
    def _cancel_category_deliveries(
        cursor,
        active_connection,
        user_id,
        event_type_id
    ):

        from Model.notification_model import Notification

        cursor.execute("""
            SELECT n.event_id
            FROM notifications n
            JOIN events e
                ON e.id = n.event_id
            JOIN notification_deliveries d
                ON d.notification_id = n.id
            LEFT JOIN user_event_subscriptions es
                ON es.user_id = n.user_id
                AND es.event_id = e.id
            WHERE n.user_id = %s
                AND e.type_id = %s
                AND COALESCE(es.notify_enabled, FALSE) = FALSE
                AND (
                    d.delivery_status IN ('Pending', 'Processing')
                    OR (
                        d.delivery_status = 'Failed'
                        AND d.next_attempt_at IS NOT NULL
                    )
                )
            ORDER BY n.event_id
            FOR UPDATE
        """, (
            user_id,
            event_type_id
        ))

        event_ids = sorted({
            row[0]
            for row in cursor.fetchall()
        })

        for event_id in event_ids:

            Notification.cancel_user_deliveries(
                user_id,
                connection=active_connection,
                event_id=event_id,
                error_code="EventSubscriptionDisabled"
            )