import re
import secrets

from dataclasses import dataclass, field
from datetime import datetime

from Model.user_model import User, user_cursor


# ============================================================
# NOTIFICATION CONFIGURATION
# ============================================================

NOTIFICATION_TYPES = (
    "Account",
    "Security",
    "Events",
    "Volunteer",
    "Donor",
    "Attendee",
    "Inventory",
    "Administrative",
    "System"
)

NOTIFICATION_CHANNELS = (
    "InApp",
    "Email",
    "SMS"
)

DELIVERY_CHANNELS = (
    "Email",
    "SMS"
)

DELIVERY_STATUSES = (
    "Pending",
    "Processing",
    "Sent",
    "Failed",
    "Cancelled"
)

MAX_DELIVERY_ATTEMPTS = 5

INITIAL_RETRY_DELAY_SECONDS = 60

MAX_RETRY_DELAY_SECONDS = 3600

PROCESSING_TIMEOUT_SECONDS = 900

CLAIM_TOKEN_RANDOM_BYTES = 32

MAX_NOTIFICATION_TITLE_LENGTH = 150

MAX_NOTIFICATION_MESSAGE_BYTES = 65535

MAX_NOTIFICATION_TYPE_LENGTH = 50

MAX_PROVIDER_MESSAGE_ID_LENGTH = 255

CLAIM_TOKEN_PATTERN = re.compile(
    r"[a-f0-9]{64}"
)

NOTIFICATION_TYPE_PATTERN = re.compile(
    r"[A-Za-z][A-Za-z0-9_.-]{0,49}"
)

DELIVERY_ERROR_CODES = (
    "ProviderUnavailable",
    "ProviderRejected",
    "RateLimited",
    "NetworkError",
    "Timeout",
    "InvalidRecipient",
    "AuthenticationFailed",
    "ConfigurationError",
    "UnknownError",
    "ProcessingTimeout",
    "RecipientIneligible",
    "PreferenceDisabled",
    "ContactChanged",
    "AccountInactive",
    "EventSubscriptionDisabled",
    "Cancelled"
)

NOTIFICATION_COLUMNS = """
    n.id,
    n.user_id,
    n.event_id,
    n.title,
    n.message,
    n.notification_type,
    n.in_app_visible,
    n.is_read,
    n.created_at,
    n.read_at
"""

DELIVERY_COLUMNS = """
    d.id,
    d.notification_id,
    d.channel,
    d.delivery_status,
    d.attempt_count,
    d.created_at,
    d.last_attempt_at,
    d.next_attempt_at,
    d.sent_at,
    d.cancelled_at,
    d.processing_started_at,
    d.provider_message_id,
    d.error_message
"""

ELIGIBLE_DELIVERY_FILTER = """
    (
        (
            d.delivery_status = 'Pending'
            AND (
                d.next_attempt_at IS NULL
                OR d.next_attempt_at <= UTC_TIMESTAMP()
            )
        )
        OR (
            d.delivery_status = 'Failed'
            AND d.next_attempt_at IS NOT NULL
            AND d.next_attempt_at <= UTC_TIMESTAMP()
        )
    )
"""


# ============================================================
# CLAIMED DELIVERY RESULT
# ============================================================

@dataclass(frozen=True)
class ClaimedDelivery:
    """
    Represents an external notification delivery claim.

    This result is intended only for trusted server-side
    notification processing.

    Do not log or serialize this object directly.
    """

    id: int
    notification_id: int
    user_id: int

    channel: str

    claim_token: str = field(repr=False)

    recipient: str = field(repr=False)

    title: str = field(repr=False)
    message: str = field(repr=False)

    notification_type: str

    event_id: int | None

    attempt_count: int

    processing_started_at: datetime


# ============================================================
# NOTIFICATION MODEL
# ============================================================

@dataclass
class Notification:

    user_id: int

    title: str = field(repr=False)
    message: str = field(repr=False)

    notification_type: str = "System"

    event_id: int | None = None

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_notification_id(notification_id):

        if (
            type(notification_id) is not int
            or notification_id <= 0
        ):

            raise ValueError(
                "Invalid notification ID."
            )

        return notification_id

    @staticmethod
    def validate_delivery_id(delivery_id):

        if (
            type(delivery_id) is not int
            or delivery_id <= 0
        ):

            raise ValueError(
                "Invalid notification delivery ID."
            )

        return delivery_id

    @staticmethod
    def validate_event_id(event_id):

        if event_id is None:
            return None

        if (
            type(event_id) is not int
            or event_id <= 0
        ):

            raise ValueError(
                "Invalid event ID."
            )

        return event_id

    @staticmethod
    def validate_title(title):

        if not isinstance(title, str):

            raise ValueError(
                "Notification title must be a string."
            )

        title = title.strip()

        if (
            not title
            or len(title) > MAX_NOTIFICATION_TITLE_LENGTH
        ):

            raise ValueError(
                "Invalid notification title length."
            )

        if any(
            character in title
            for character in ("\r", "\n", "\x00")
        ):

            raise ValueError(
                "Notification title contains "
                "invalid characters."
            )

        return title

    @staticmethod
    def validate_message(message):

        if not isinstance(message, str):

            raise ValueError(
                "Notification message must be a string."
            )

        message = message.strip()

        if not message or "\x00" in message:

            raise ValueError(
                "Invalid notification message."
            )

        if (
            len(message.encode("utf-8"))
            > MAX_NOTIFICATION_MESSAGE_BYTES
        ):

            raise ValueError(
                "Notification message is too long."
            )

        return message

    @staticmethod
    def validate_notification_type(notification_type):

        if (
            not isinstance(notification_type, str)
            or NOTIFICATION_TYPE_PATTERN.fullmatch(
                notification_type
            ) is None
        ):

            raise ValueError(
                "Invalid notification type."
            )

        return notification_type

    @staticmethod
    def validate_channel(channel):

        if channel not in NOTIFICATION_CHANNELS:

            raise ValueError(
                "Invalid notification channel."
            )

        return channel

    @staticmethod
    def validate_delivery_channel(channel):

        if channel not in DELIVERY_CHANNELS:

            raise ValueError(
                "Invalid notification delivery channel."
            )

        return channel

    @staticmethod
    def validate_delivery_status(delivery_status):

        if delivery_status not in DELIVERY_STATUSES:

            raise ValueError(
                "Invalid notification delivery status."
            )

        return delivery_status

    @staticmethod
    def validate_boolean(value, field_name):

        if type(value) is bool:
            return value

        if type(value) is int and value in (0, 1):
            return bool(value)

        raise ValueError(
            f"{field_name} must be True or False."
        )

    @staticmethod
    def validate_claim_token(claim_token):

        if (
            not isinstance(claim_token, str)
            or CLAIM_TOKEN_PATTERN.fullmatch(
                claim_token
            ) is None
        ):

            raise ValueError(
                "Invalid delivery claim token."
            )

        return claim_token

    @staticmethod
    def validate_error_code(error_code):

        if error_code not in DELIVERY_ERROR_CODES:

            raise ValueError(
                "Invalid notification delivery error code."
            )

        return error_code

    @staticmethod
    def validate_provider_message_id(provider_message_id):

        if provider_message_id is None:
            return None

        if not isinstance(provider_message_id, str):

            raise ValueError(
                "Provider message ID must be a string."
            )

        provider_message_id = (
            provider_message_id.strip()
        )

        if (
            not provider_message_id
            or len(provider_message_id)
            > MAX_PROVIDER_MESSAGE_ID_LENGTH
        ):

            raise ValueError(
                "Invalid provider message ID length."
            )

        if any(
            ord(character) < 32
            or ord(character) == 127
            for character in provider_message_id
        ):

            raise ValueError(
                "Provider message ID contains "
                "invalid characters."
            )

        return provider_message_id

    @staticmethod
    def validate_pagination(limit, offset):

        if (
            type(limit) is not int
            or not 1 <= limit <= 500
        ):

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

    @staticmethod
    def validate_channels(channels):

        if not isinstance(
            channels,
            (tuple, list, set, frozenset)
        ):

            raise ValueError(
                "Notification channels must be "
                "a collection."
            )

        validated_channels = set()

        for channel in channels:

            validated_channels.add(
                Notification.validate_channel(
                    channel
                )
            )

        return tuple(
            channel
            for channel in NOTIFICATION_CHANNELS
            if channel in validated_channels
        )

    def validate(self):

        User.validate_user_id(
            self.user_id
        )

        self.title = self.validate_title(
            self.title
        )

        self.message = self.validate_message(
            self.message
        )

        self.notification_type = (
            self.validate_notification_type(
                self.notification_type
            )
        )

        self.event_id = self.validate_event_id(
            self.event_id
        )

    # ========================================================
    # TRANSACTION SUPPORT
    # ========================================================

    @staticmethod
    def _require_transaction(connection):

        if (
            connection is None
            or not connection.in_transaction
        ):

            raise RuntimeError(
                "Notification lifecycle operations "
                "require an active shared transaction."
            )

    # ========================================================
    # ACCOUNT AND PREFERENCE ROW LOCKING
    # ========================================================

    @staticmethod
    def _lock_user(cursor, user_id):

        cursor.execute("""
            SELECT
                id,
                account_status,
                email,
                email_verified_at
            FROM users
            WHERE id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    @staticmethod
    def _lock_profile(cursor, user_id):

        cursor.execute("""
            SELECT
                phone,
                phone_verified_at
            FROM user_profiles
            WHERE user_id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    @staticmethod
    def _lock_preferences(cursor, user_id):

        cursor.execute("""
            SELECT
                email_notifications,
                sms_notifications,
                event_notifications,
                in_app_notifications
            FROM user_preferences
            WHERE user_id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        return cursor.fetchone()

    @staticmethod
    def _lock_recipient_context(cursor, user_id):
        """
        Lock recipient records in a consistent order.

        Account, profile and preference locks coordinate
        notification operations with account changes and
        notification subscription changes.
        """

        account = Notification._lock_user(
            cursor,
            user_id
        )

        if account is None:
            return None

        profile = Notification._lock_profile(
            cursor,
            user_id
        )

        preferences = Notification._lock_preferences(
            cursor,
            user_id
        )

        return {
            "account": account,
            "profile": profile,
            "preferences": preferences
        }

    # ========================================================
    # NOTIFICATION CHANNEL ELIGIBILITY
    # ========================================================

    @staticmethod
    def _is_event_notification(
        notification_type,
        event_id
    ):

        return (
            notification_type.casefold() == "events"
            or event_id is not None
        )

    @staticmethod
    def _get_eligible_channels(
        context,
        notification_type,
        event_id=None,
        cursor=None,
        lock_event=False
    ):
        """
        Determine eligible notification channels using
        locked account and preference records.

        Missing preferences do not imply consent.
        """

        if context is None:
            return ()

        account = context["account"]
        profile = context["profile"]
        preferences = context["preferences"]

        if (
            account["account_status"] != "Active"
            or preferences is None
        ):

            return ()

        if Notification._is_event_notification(
            notification_type,
            event_id
        ):

            if not preferences["event_notifications"]:
                return ()

            if event_id is None or cursor is None:
                return ()

            query = """
                SELECT COALESCE(es.notify_enabled, ep.notify_enabled, FALSE) AS notify_enabled
                FROM events e
                LEFT JOIN user_event_preferences ep
                    ON ep.event_type_id = e.type_id
                    AND ep.user_id = %s
                LEFT JOIN user_event_subscriptions es
                    ON es.event_id = e.id
                    AND es.user_id = %s
                WHERE e.id = %s
            """

            if lock_event:
                query += " FOR SHARE"

            cursor.execute(query, (
                account["id"],
                account["id"],
                event_id
            ))

            event_preference = cursor.fetchone()

            if (
                event_preference is None
                or not event_preference["notify_enabled"]
            ):

                return ()

        channels = []

        # --------------------------------------------
        # In-app notification eligibility
        # --------------------------------------------

        if preferences["in_app_notifications"]:

            channels.append(
                "InApp"
            )

        # --------------------------------------------
        # Email notification eligibility
        # --------------------------------------------

        if (
            preferences["email_notifications"]
            and account["email"]
            and account["email"].strip()
            and account["email_verified_at"] is not None
        ):

            channels.append(
                "Email"
            )

        # --------------------------------------------
        # SMS notification eligibility
        # --------------------------------------------

        if (
            preferences["sms_notifications"]
            and profile is not None
            and profile["phone"]
            and profile["phone"].strip()
            and profile["phone_verified_at"] is not None
        ):

            channels.append(
                "SMS"
            )

        return tuple(channels)

    @staticmethod
    def get_eligible_channels(
        user_id,
        notification_type="System",
        event_id=None,
        connection=None
    ):
        """
        Retrieve currently eligible notification channels.

        This result is informational. Eligibility must be
        checked again when creating or claiming a delivery.
        """

        User.validate_user_id(user_id)

        Notification.validate_notification_type(
            notification_type
        )

        Notification.validate_event_id(
            event_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute("""
                SELECT
                    u.id,
                    u.account_status,
                    u.email,
                    u.email_verified_at,
                    up.phone,
                    up.phone_verified_at,
                    p.id AS preferences_id,
                    p.email_notifications,
                    p.sms_notifications,
                    p.event_notifications,
                    p.in_app_notifications
                FROM users u
                LEFT JOIN user_profiles up
                  ON up.user_id = u.id
                LEFT JOIN user_preferences p
                  ON p.user_id = u.id
                WHERE u.id = %s
            """, (
                user_id,
            ))

            record = cursor.fetchone()

            if (
                record is None
                or record["preferences_id"] is None
            ):

                return ()

            context = {
                "account": record,
                "profile": record,
                "preferences": record
            }

            return Notification._get_eligible_channels(
                context,
                notification_type,
                event_id,
                cursor=cursor
            )

    # ========================================================
    # CREATE NOTIFICATION
    # ========================================================

    def save(
        self,
        channels=None,
        connection=None
    ):
        """
        Create a notification and its eligible external
        delivery records within the same transaction.

        None means all currently eligible channels.

        Return None when no requested channels are
        currently eligible.

        Essential account security messages must use
        their dedicated secure delivery workflows.
        """

        if self.id is not None:

            raise ValueError(
                "This notification already exists."
            )

        self.validate()

        if channels is None:

            requested_channels = (
                NOTIFICATION_CHANNELS
            )

        else:

            requested_channels = (
                self.validate_channels(
                    channels
                )
            )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = self._lock_recipient_context(
                cursor,
                self.user_id
            )

            if context is None:

                raise ValueError(
                    "Notification recipient not found."
                )

            eligible_channels = (
                self._get_eligible_channels(
                    context,
                    self.notification_type,
                    self.event_id,
                    cursor=cursor,
                    lock_event=True
                )
            )

            selected_channels = tuple(
                channel
                for channel in requested_channels
                if channel in eligible_channels
            )

            if not selected_channels:
                return None

            in_app_visible = (
                "InApp" in selected_channels
            )

            # --------------------------------------------
            # Create the parent notification
            # --------------------------------------------

            cursor.execute("""
                INSERT INTO notifications (
                    user_id,
                    event_id,
                    title,
                    message,
                    notification_type,
                    in_app_visible,
                    is_read,
                    created_at,
                    read_at
                )
                VALUES (
                    %s, %s, %s,
                    %s, %s, %s,
                    FALSE,
                    UTC_TIMESTAMP(),
                    NULL
                )
            """, (
                self.user_id,
                self.event_id,
                self.title,
                self.message,
                self.notification_type,
                in_app_visible
            ))

            notification_id = cursor.lastrowid

            # --------------------------------------------
            # Create eligible external deliveries
            # --------------------------------------------

            for channel in DELIVERY_CHANNELS:

                if channel not in selected_channels:
                    continue

                cursor.execute("""
                    INSERT INTO notification_deliveries (
                        notification_id,
                        channel,
                        delivery_status,
                        attempt_count,
                        created_at
                    )
                    VALUES (
                        %s,
                        %s,
                        'Pending',
                        0,
                        UTC_TIMESTAMP()
                    )
                """, (
                    notification_id,
                    channel
                ))

        self.id = notification_id

        return self.id

    @staticmethod
    def create(
        user_id,
        title,
        message,
        notification_type="System",
        event_id=None,
        channels=None,
        connection=None
    ):

        notification = Notification(
            user_id=user_id,
            title=title,
            message=message,
            notification_type=notification_type,
            event_id=event_id
        )

        return notification.save(
            channels=channels,
            connection=connection
        )

    # ========================================================
    # RETRIEVE INDIVIDUAL NOTIFICATION
    # ========================================================

    @staticmethod
    def get_by_id(
        notification_id,
        user_id,
        connection=None
    ):
        """
        Retrieve a visible notification belonging to
        the specified user.
        """

        Notification.validate_notification_id(
            notification_id
        )

        User.validate_user_id(
            user_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {NOTIFICATION_COLUMNS}
                FROM notifications n
                WHERE n.id = %s
                  AND n.user_id = %s
                  AND n.in_app_visible = TRUE
            """, (
                notification_id,
                user_id
            ))

            return cursor.fetchone()

    # ========================================================
    # NOTIFICATION FILTER SUPPORT
    # ========================================================

    @staticmethod
    def _build_user_filters(
        user_id,
        unread_only=False,
        notification_type=None,
        event_id=None
    ):

        User.validate_user_id(
            user_id
        )

        unread_only = Notification.validate_boolean(
            unread_only,
            "Unread only"
        )

        conditions = [
            "n.user_id = %s",
            "n.in_app_visible = TRUE"
        ]

        parameters = [
            user_id
        ]

        if unread_only:

            conditions.append(
                "n.is_read = FALSE"
            )

        if notification_type is not None:

            Notification.validate_notification_type(
                notification_type
            )

            conditions.append(
                "n.notification_type = %s"
            )

            parameters.append(
                notification_type
            )

        if event_id is not None:

            Notification.validate_event_id(
                event_id
            )

            conditions.append(
                "n.event_id = %s"
            )

            parameters.append(
                event_id
            )

        where_clause = (
            " WHERE "
            + " AND ".join(conditions)
        )

        return where_clause, parameters

    # ========================================================
    # RETRIEVE USER NOTIFICATIONS
    # ========================================================

    @staticmethod
    def get_user_notifications(
        user_id,
        unread_only=False,
        notification_type=None,
        event_id=None,
        limit=100,
        offset=0,
        connection=None
    ):

        Notification.validate_pagination(
            limit,
            offset
        )

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=user_id,
                unread_only=unread_only,
                notification_type=notification_type,
                event_id=event_id
            )
        )

        parameters.extend(
            [limit, offset]
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {NOTIFICATION_COLUMNS}
                FROM notifications n
                {where_clause}
                ORDER BY
                    n.created_at DESC,
                    n.id DESC
                LIMIT %s OFFSET %s
            """, tuple(parameters))

            return cursor.fetchall()

    @staticmethod
    def get_latest_notification(
        user_id,
        connection=None
    ):

        records = Notification.get_user_notifications(
            user_id=user_id,
            limit=1,
            connection=connection
        )

        return records[0] if records else None

    @staticmethod
    def get_unread_notifications(
        user_id,
        limit=100,
        offset=0,
        connection=None
    ):

        return Notification.get_user_notifications(
            user_id=user_id,
            unread_only=True,
            limit=limit,
            offset=offset,
            connection=connection
        )

    # ========================================================
    # NOTIFICATION COUNTS
    # ========================================================

    @staticmethod
    def count_user_notifications(
        user_id,
        unread_only=False,
        notification_type=None,
        event_id=None,
        connection=None
    ):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=user_id,
                unread_only=unread_only,
                notification_type=notification_type,
                event_id=event_id
            )
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM notifications n
                {where_clause}
            """, tuple(parameters))

            return cursor.fetchone()[0]

    @staticmethod
    def count_unread_notifications(
        user_id,
        connection=None
    ):

        return Notification.count_user_notifications(
            user_id=user_id,
            unread_only=True,
            connection=connection
        )

    @staticmethod
    def has_unread_notifications(
        user_id,
        connection=None
    ):

        return (
            Notification.count_unread_notifications(
                user_id=user_id,
                connection=connection
            ) > 0
        )

    # ========================================================
    # NOTIFICATION READ STATUS
    # ========================================================

    @staticmethod
    def _update_read_status(
        notification_id,
        user_id,
        is_read,
        connection=None
    ):

        Notification.validate_notification_id(
            notification_id
        )

        User.validate_user_id(
            user_id
        )

        is_read = Notification.validate_boolean(
            is_read,
            "Read status"
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:
                return False

            cursor.execute("""
                UPDATE notifications
                SET
                    is_read = %s,
                    read_at = CASE
                        WHEN %s = TRUE
                            THEN COALESCE(
                                read_at,
                                GREATEST(
                                    UTC_TIMESTAMP(),
                                    created_at
                                )
                            )
                        ELSE NULL
                    END
                WHERE id = %s
                  AND user_id = %s
                  AND in_app_visible = TRUE
            """, (
                is_read,
                is_read,
                notification_id,
                user_id
            ))

            if cursor.rowcount > 0:
                return True

            # A notification may already have the
            # requested read status.

            cursor.execute("""
                SELECT id
                FROM notifications
                WHERE id = %s
                  AND user_id = %s
                  AND in_app_visible = TRUE
                  AND is_read = %s
                FOR UPDATE
            """, (
                notification_id,
                user_id,
                is_read
            ))

            return cursor.fetchone() is not None

    @staticmethod
    def mark_as_read(
        notification_id,
        user_id,
        connection=None
    ):

        return Notification._update_read_status(
            notification_id=notification_id,
            user_id=user_id,
            is_read=True,
            connection=connection
        )

    @staticmethod
    def mark_as_unread(
        notification_id,
        user_id,
        connection=None
    ):

        return Notification._update_read_status(
            notification_id=notification_id,
            user_id=user_id,
            is_read=False,
            connection=connection
        )

    @staticmethod
    def mark_all_as_read(
        user_id,
        connection=None
    ):

        User.validate_user_id(
            user_id
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute("""
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            if cursor.fetchone() is None:
                return 0

            cursor.execute("""
                UPDATE notifications
                SET
                    is_read = TRUE,
                    read_at = GREATEST(
                        UTC_TIMESTAMP(),
                        created_at
                    )
                WHERE user_id = %s
                  AND in_app_visible = TRUE
                  AND is_read = FALSE
            """, (
                user_id,
            ))

            return cursor.rowcount

    # ========================================================
    # RETRIEVE DELIVERY METADATA
    # ========================================================

    @staticmethod
    def get_delivery_by_id(
        delivery_id,
        user_id,
        connection=None
    ):
        """
        Retrieve delivery metadata for trusted
        server-side operations.

        Claim tokens and recipient contact information
        are intentionally excluded.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        User.validate_user_id(
            user_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {DELIVERY_COLUMNS}
                FROM notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                WHERE d.id = %s
                  AND n.user_id = %s
            """, (
                delivery_id,
                user_id
            ))

            return cursor.fetchone()

    @staticmethod
    def get_notification_deliveries(
        notification_id,
        user_id,
        connection=None
    ):

        Notification.validate_notification_id(
            notification_id
        )

        User.validate_user_id(
            user_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {DELIVERY_COLUMNS}
                FROM notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                WHERE d.notification_id = %s
                  AND n.user_id = %s
                ORDER BY d.id ASC
            """, (
                notification_id,
                user_id
            ))

            return cursor.fetchall()

    # ========================================================
    # DELIVERY QUEUE RETRIEVAL
    # ========================================================

    @staticmethod
    def get_eligible_deliveries(
        channel=None,
        limit=100,
        connection=None
    ):
        """
        Retrieve delivery candidates for trusted workers.

        Queue retrieval does not claim deliveries or
        establish final recipient eligibility.
        """

        Notification.validate_pagination(
            limit,
            0
        )

        conditions = [
            ELIGIBLE_DELIVERY_FILTER,
            "d.attempt_count < %s"
        ]

        parameters = [
            MAX_DELIVERY_ATTEMPTS
        ]

        if channel is not None:

            Notification.validate_delivery_channel(
                channel
            )

            conditions.append(
                "d.channel = %s"
            )

            parameters.append(
                channel
            )

        where_clause = (
            " WHERE "
            + " AND ".join(conditions)
        )

        parameters.append(
            limit
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    d.id,
                    d.notification_id,
                    n.user_id,
                    d.channel,
                    d.delivery_status,
                    d.attempt_count,
                    d.created_at,
                    d.next_attempt_at
                FROM notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                {where_clause}
                ORDER BY
                    COALESCE(
                        d.next_attempt_at,
                        d.created_at
                    ) ASC,
                    d.id ASC
                LIMIT %s
            """, tuple(parameters))

            return cursor.fetchall()

    # ========================================================
    # DELIVERY ROW LOCKING
    # ========================================================

    @staticmethod
    def _lock_delivery_context(
        cursor,
        delivery_id
    ):
        """
        Identify the recipient, acquire account-level
        locks and then lock the notification and delivery.

        The initial lookup is not an authorization or
        lifecycle decision.
        """

        cursor.execute("""
            SELECT
                n.id AS notification_id,
                n.user_id
            FROM notification_deliveries d
            JOIN notifications n
              ON n.id = d.notification_id
            WHERE d.id = %s
        """, (
            delivery_id,
        ))

        owner = cursor.fetchone()

        if owner is None:
            return None

        user_id = owner["user_id"]

        context = (
            Notification._lock_recipient_context(
                cursor,
                user_id
            )
        )

        if context is None:
            return None

        cursor.execute(f"""
            SELECT {NOTIFICATION_COLUMNS}
            FROM notifications n
            WHERE n.id = %s
              AND n.user_id = %s
            FOR UPDATE
        """, (
            owner["notification_id"],
            user_id
        ))

        notification = cursor.fetchone()

        if notification is None:
            return None

        cursor.execute(f"""
            SELECT
                {DELIVERY_COLUMNS},
                d.claim_token,
                CASE
                    WHEN d.next_attempt_at IS NULL
                        THEN TRUE
                    ELSE
                        d.next_attempt_at
                        <= UTC_TIMESTAMP()
                END AS retry_due
            FROM notification_deliveries d
            WHERE d.id = %s
              AND d.notification_id = %s
            FOR UPDATE
        """, (
            delivery_id,
            notification["id"]
        ))

        delivery = cursor.fetchone()

        if delivery is None:
            return None

        context["notification"] = notification
        context["delivery"] = delivery

        return context

    # ========================================================
    # DELIVERY CLAIM TOKEN GENERATION
    # ========================================================

    @staticmethod
    def generate_claim_token():

        return secrets.token_hex(
            CLAIM_TOKEN_RANDOM_BYTES
        )

    @staticmethod
    def _claim_matches(
        delivery,
        claim_token
    ):

        stored_token = delivery["claim_token"]

        return (
            delivery["delivery_status"] == "Processing"
            and stored_token is not None
            and secrets.compare_digest(
                stored_token,
                claim_token
            )
        )

    # ========================================================
    # CLAIM EXTERNAL DELIVERY
    # ========================================================

    @staticmethod
    def claim_delivery(
        delivery_id,
        connection
    ):
        """
        Atomically claim an eligible external delivery.

        The caller must commit the claim transaction
        before contacting an external provider.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return None

            notification = context["notification"]
            delivery = context["delivery"]

            status = delivery["delivery_status"]

            if status not in ("Pending", "Failed"):
                return None

            if (
                status == "Failed"
                and delivery["next_attempt_at"] is None
            ):

                return None

            if not delivery["retry_due"]:
                return None

            if (
                delivery["attempt_count"]
                >= MAX_DELIVERY_ATTEMPTS
            ):

                cursor.execute("""
                    UPDATE notification_deliveries
                    SET
                        delivery_status = 'Failed',
                        next_attempt_at = NULL,
                        error_message = 'UnknownError'
                    WHERE id = %s
                """, (
                    delivery_id,
                ))

                return None

            # --------------------------------------------
            # Revalidate recipient eligibility
            # --------------------------------------------

            eligible_channels = (
                Notification._get_eligible_channels(
                    context,
                    notification["notification_type"],
                    notification["event_id"],
                    cursor=cursor,
                    lock_event=True
                )
            )

            channel = delivery["channel"]

            if channel not in eligible_channels:

                Notification._cancel_with_cursor(
                    cursor=cursor,
                    delivery_id=delivery_id,
                    error_code="RecipientIneligible"
                )

                return None

            if channel == "Email":

                recipient = context["account"]["email"]

            else:

                recipient = context["profile"]["phone"]

            # --------------------------------------------
            # Create the processing claim
            # --------------------------------------------

            claim_token = (
                Notification.generate_claim_token()
            )

            cursor.execute("""
                UPDATE notification_deliveries
                SET
                    delivery_status = 'Processing',
                    attempt_count = attempt_count + 1,
                    last_attempt_at = GREATEST(
                        UTC_TIMESTAMP(),
                        created_at,
                        COALESCE(
                            last_attempt_at,
                            created_at
                        )
                    ),
                    processing_started_at = GREATEST(
                        UTC_TIMESTAMP(),
                        created_at
                    ),
                    claim_token = %s,
                    next_attempt_at = NULL,
                    provider_message_id = NULL,
                    error_message = NULL
                WHERE id = %s
                  AND delivery_status IN (
                      'Pending',
                      'Failed'
                  )
                  AND attempt_count < %s
            """, (
                claim_token,
                delivery_id,
                MAX_DELIVERY_ATTEMPTS
            ))

            if cursor.rowcount != 1:

                raise RuntimeError(
                    "Unable to claim notification delivery."
                )

            cursor.execute("""
                SELECT
                    attempt_count,
                    processing_started_at
                FROM notification_deliveries
                WHERE id = %s
            """, (
                delivery_id,
            ))

            claimed = cursor.fetchone()

            if claimed is None:

                raise RuntimeError(
                    "Unable to retrieve claimed delivery."
                )

            return ClaimedDelivery(
                id=delivery_id,
                notification_id=notification["id"],
                user_id=notification["user_id"],
                channel=channel,
                claim_token=claim_token,
                recipient=recipient,
                title=notification["title"],
                message=notification["message"],
                notification_type=(
                    notification["notification_type"]
                ),
                event_id=notification["event_id"],
                attempt_count=claimed["attempt_count"],
                processing_started_at=(
                    claimed["processing_started_at"]
                )
            )

    # ========================================================
    # REVALIDATE PROCESSING CLAIM
    # ========================================================

    @staticmethod
    def validate_delivery_claim(
        delivery_id,
        claim_token,
        expected_recipient,
        connection
    ):
        """
        Revalidate a processing claim immediately before
        external transmission.

        The caller must finish the transaction before
        performing the external network request.

        This check cannot eliminate every race between
        preference changes and external transmission.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification.validate_claim_token(
            claim_token
        )

        Notification._require_transaction(
            connection
        )

        if (
            not isinstance(expected_recipient, str)
            or not expected_recipient
        ):

            raise ValueError(
                "Invalid expected recipient."
            )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return False

            delivery = context["delivery"]
            notification = context["notification"]

            if not Notification._claim_matches(
                delivery,
                claim_token
            ):

                return False

            cursor.execute("""
                SELECT
                    processing_started_at
                    > TIMESTAMPADD(
                        SECOND,
                        %s,
                        UTC_TIMESTAMP()
                    ) AS claim_current
                FROM notification_deliveries
                WHERE id = %s
                  AND delivery_status = 'Processing'
                  AND claim_token = %s
                FOR UPDATE
            """, (
                -PROCESSING_TIMEOUT_SECONDS,
                delivery_id,
                claim_token
            ))

            claim_status = cursor.fetchone()

            if (
                claim_status is None
                or not claim_status["claim_current"]
            ):

                return False

            eligible_channels = (
                Notification._get_eligible_channels(
                    context,
                    notification["notification_type"],
                    notification["event_id"],
                    cursor=cursor,
                    lock_event=True
                )
            )

            channel = delivery["channel"]

            if channel not in eligible_channels:

                Notification._cancel_with_cursor(
                    cursor=cursor,
                    delivery_id=delivery_id,
                    error_code="RecipientIneligible",
                    claim_token=claim_token
                )

                return False

            if channel == "Email":

                recipient = context["account"]["email"]

            else:

                recipient = context["profile"]["phone"]

            if recipient != expected_recipient:

                Notification._cancel_with_cursor(
                    cursor=cursor,
                    delivery_id=delivery_id,
                    error_code="ContactChanged",
                    claim_token=claim_token
                )

                return False

            return True

    # ========================================================
    # COMPLETE SUCCESSFUL DELIVERY
    # ========================================================

    @staticmethod
    def mark_delivery_sent(
        delivery_id,
        claim_token,
        connection,
        provider_message_id=None
    ):
        """
        Record successful acceptance by an external
        notification provider.

        Sent does not guarantee that the recipient
        received or opened the notification.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification.validate_claim_token(
            claim_token
        )

        provider_message_id = (
            Notification.validate_provider_message_id(
                provider_message_id
            )
        )

        Notification._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return False

            if not Notification._claim_matches(
                context["delivery"],
                claim_token
            ):

                return False

            cursor.execute("""
                UPDATE notification_deliveries
                SET
                    delivery_status = 'Sent',
                    sent_at = GREATEST(
                        UTC_TIMESTAMP(),
                        created_at,
                        COALESCE(
                            last_attempt_at,
                            created_at
                        )
                    ),
                    next_attempt_at = NULL,
                    processing_started_at = NULL,
                    claim_token = NULL,
                    provider_message_id = %s,
                    error_message = NULL
                WHERE id = %s
                  AND delivery_status = 'Processing'
                  AND claim_token = %s
            """, (
                provider_message_id,
                delivery_id,
                claim_token
            ))

            return cursor.rowcount == 1

    # ========================================================
    # DELIVERY RETRY CONFIGURATION
    # ========================================================

    @staticmethod
    def get_retry_delay_seconds(attempt_count):

        if (
            type(attempt_count) is not int
            or attempt_count < 1
        ):

            raise ValueError(
                "Invalid delivery attempt count."
            )

        if attempt_count >= MAX_DELIVERY_ATTEMPTS:
            return None

        delay = (
            INITIAL_RETRY_DELAY_SECONDS
            * (2 ** (attempt_count - 1))
        )

        return min(
            delay,
            MAX_RETRY_DELAY_SECONDS
        )

    # ========================================================
    # RECORD FAILED DELIVERY
    # ========================================================

    @staticmethod
    def _fail_with_cursor(
        cursor,
        delivery_id,
        claim_token,
        error_code,
        retry_delay=None
    ):

        cursor.execute("""
            UPDATE notification_deliveries
            SET
                delivery_status = 'Failed',
                processing_started_at = NULL,
                claim_token = NULL,
                provider_message_id = NULL,
                error_message = %s,
                next_attempt_at = CASE
                    WHEN %s IS NULL
                        THEN NULL
                    ELSE TIMESTAMPADD(
                        SECOND,
                        %s,
                        GREATEST(
                            UTC_TIMESTAMP(),
                            created_at,
                            COALESCE(
                                last_attempt_at,
                                created_at
                            )
                        )
                    )
                END
            WHERE id = %s
              AND delivery_status = 'Processing'
              AND claim_token = %s
        """, (
            error_code,
            retry_delay,
            retry_delay,
            delivery_id,
            claim_token
        ))

        return cursor.rowcount == 1

    @staticmethod
    def mark_delivery_failed(
        delivery_id,
        claim_token,
        error_code,
        connection,
        retryable=False
    ):
        """
        Record a failed delivery attempt.

        Retries must be explicitly authorized by the
        notification service after evaluating the
        provider failure.

        Only predefined error codes are stored. Raw
        provider exceptions and response bodies must
        never be passed to this method.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification.validate_claim_token(
            claim_token
        )

        Notification.validate_error_code(
            error_code
        )

        retryable = Notification.validate_boolean(
            retryable,
            "Retryable"
        )

        Notification._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return False

            delivery = context["delivery"]
            notification = context["notification"]

            if not Notification._claim_matches(
                delivery,
                claim_token
            ):

                return False

            retry_delay = None

            if retryable:

                eligible_channels = (
                    Notification._get_eligible_channels(
                        context,
                        notification["notification_type"],
                        notification["event_id"],
                        cursor=cursor,
                        lock_event=True
                    )
                )

                if delivery["channel"] in eligible_channels:

                    retry_delay = (
                        Notification.get_retry_delay_seconds(
                            delivery["attempt_count"]
                        )
                    )

            return Notification._fail_with_cursor(
                cursor=cursor,
                delivery_id=delivery_id,
                claim_token=claim_token,
                error_code=error_code,
                retry_delay=retry_delay
            )

    # ========================================================
    # INTERNAL DELIVERY CANCELLATION
    # ========================================================

    @staticmethod
    def _cancel_with_cursor(
        cursor,
        delivery_id,
        error_code,
        claim_token=None
    ):
        """
        Cancel a pending or scheduled retry delivery.

        A processing delivery requires its current
        claim token for worker-coordinated cancellation.
        """

        parameters = [
            error_code,
            delivery_id
        ]

        status_filter = """
            (
                delivery_status = 'Pending'
                OR (
                    delivery_status = 'Failed'
                    AND next_attempt_at IS NOT NULL
                )
            )
        """

        if claim_token is not None:

            status_filter = """
                (
                    delivery_status = 'Processing'
                    AND claim_token = %s
                )
            """

            parameters.append(
                claim_token
            )

        cursor.execute(f"""
            UPDATE notification_deliveries
            SET
                delivery_status = 'Cancelled',
                cancelled_at = GREATEST(
                    UTC_TIMESTAMP(),
                    created_at,
                    COALESCE(
                        last_attempt_at,
                        created_at
                    )
                ),
                next_attempt_at = NULL,
                processing_started_at = NULL,
                claim_token = NULL,
                error_message = %s
            WHERE id = %s
              AND {status_filter}
        """, tuple(parameters))

        return cursor.rowcount == 1

    # ========================================================
    # CANCEL INDIVIDUAL DELIVERY
    # ========================================================

    @staticmethod
    def cancel_delivery(
        delivery_id,
        connection,
        error_code="Cancelled",
        claim_token=None
    ):

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification.validate_error_code(
            error_code
        )

        Notification._require_transaction(
            connection
        )

        if claim_token is not None:

            Notification.validate_claim_token(
                claim_token
            )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return False

            return Notification._cancel_with_cursor(
                cursor=cursor,
                delivery_id=delivery_id,
                error_code=error_code,
                claim_token=claim_token
            )

    # ========================================================
    # CANCEL OUTSTANDING USER DELIVERIES
    # ========================================================

    @staticmethod
    def cancel_user_deliveries(
        user_id,
        connection,
        channel=None,
        event_only=False,
        event_id=None,
        error_code="Cancelled"
    ):
        """
        Cancel outstanding external notification deliveries.

        Intended for preference changes, contact changes
        and account lifecycle operations.

        Pending deliveries, scheduled retries and
        processing claims are cancelled.

        Existing sent records and terminal failures
        are preserved.

        Cancelling a processing claim prevents further
        authorized processing but cannot recall a message
        already transmitted to an external provider.
        """

        User.validate_user_id(
            user_id
        )

        Notification._require_transaction(
            connection
        )

        Notification.validate_error_code(
            error_code
        )

        event_only = Notification.validate_boolean(
            event_only,
            "Event only"
        )

        Notification.validate_event_id(
            event_id
        )

        conditions = [
            "n.user_id = %s",
            """
            (
                d.delivery_status IN (
                    'Pending',
                    'Processing'
                )
                OR (
                    d.delivery_status = 'Failed'
                    AND d.next_attempt_at IS NOT NULL
                )
            )
            """
        ]

        parameters = [
            error_code,
            user_id
        ]

        if channel is not None:

            Notification.validate_delivery_channel(
                channel
            )

            conditions.append(
                "d.channel = %s"
            )

            parameters.append(
                channel
            )

        if event_only:

            conditions.append("""
                (
                    LOWER(n.notification_type) = 'events'
                    OR n.event_id IS NOT NULL
                )
            """)

        if event_id is not None:

            conditions.append(
                "n.event_id = %s"
            )

            parameters.append(
                event_id
            )

        where_clause = (
            " WHERE "
            + " AND ".join(conditions)
        )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_recipient_context(
                    cursor,
                    user_id
                )
            )

            if context is None:
                return 0

            cursor.execute(f"""
                UPDATE notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                SET
                    d.delivery_status = 'Cancelled',
                    d.cancelled_at = GREATEST(
                        UTC_TIMESTAMP(),
                        d.created_at,
                        COALESCE(
                            d.last_attempt_at,
                            d.created_at
                        )
                    ),
                    d.next_attempt_at = NULL,
                    d.processing_started_at = NULL,
                    d.claim_token = NULL,
                    d.error_message = %s
                {where_clause}
            """, tuple(parameters))

            return cursor.rowcount

    # ========================================================
    # RETRIEVE ABANDONED PROCESSING CLAIMS
    # ========================================================

    @staticmethod
    def get_abandoned_deliveries(
        limit=100,
        connection=None
    ):
        """
        Retrieve processing claims that have exceeded
        the configured processing timeout.

        The result is a candidate list. Recovery must
        revalidate each claim under row locks.
        """

        Notification.validate_pagination(
            limit,
            0
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute("""
                SELECT
                    d.id,
                    d.notification_id,
                    n.user_id,
                    d.channel,
                    d.attempt_count,
                    d.processing_started_at
                FROM notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                WHERE d.delivery_status = 'Processing'
                  AND d.processing_started_at
                      <= TIMESTAMPADD(
                          SECOND,
                          %s,
                          UTC_TIMESTAMP()
                      )
                ORDER BY
                    d.processing_started_at ASC,
                    d.id ASC
                LIMIT %s
            """, (
                -PROCESSING_TIMEOUT_SECONDS,
                limit
            ))

            return cursor.fetchall()

    # ========================================================
    # RECOVER ABANDONED PROCESSING CLAIM
    # ========================================================

    @staticmethod
    def recover_abandoned_delivery(
        delivery_id,
        connection,
        retryable=False
    ):
        """
        Recover an expired processing claim.

        Automatic retry is disabled by default because
        an abandoned claim may represent a message that
        was already accepted by an external provider.

        Retry only when the service layer has determined
        that another transmission is appropriate.
        """

        Notification.validate_delivery_id(
            delivery_id
        )

        Notification._require_transaction(
            connection
        )

        retryable = Notification.validate_boolean(
            retryable,
            "Retryable"
        )

        with user_cursor(
            connection=connection,
            dictionary=True,
            write=True
        ) as cursor:

            context = (
                Notification._lock_delivery_context(
                    cursor,
                    delivery_id
                )
            )

            if context is None:
                return False

            delivery = context["delivery"]
            notification = context["notification"]

            if delivery["delivery_status"] != "Processing":
                return False

            cursor.execute("""
                SELECT id
                FROM notification_deliveries
                WHERE id = %s
                  AND delivery_status = 'Processing'
                  AND processing_started_at
                      <= TIMESTAMPADD(
                          SECOND,
                          %s,
                          UTC_TIMESTAMP()
                      )
                FOR UPDATE
            """, (
                delivery_id,
                -PROCESSING_TIMEOUT_SECONDS
            ))

            if cursor.fetchone() is None:
                return False

            claim_token = delivery["claim_token"]

            Notification.validate_claim_token(
                claim_token
            )

            eligible_channels = (
                Notification._get_eligible_channels(
                    context,
                    notification["notification_type"],
                    notification["event_id"],
                    cursor=cursor,
                    lock_event=True
                )
            )

            if delivery["channel"] not in eligible_channels:

                return Notification._cancel_with_cursor(
                    cursor=cursor,
                    delivery_id=delivery_id,
                    error_code="RecipientIneligible",
                    claim_token=claim_token
                )

            retry_delay = None

            if retryable:

                retry_delay = (
                    Notification.get_retry_delay_seconds(
                        delivery["attempt_count"]
                    )
                )

            return Notification._fail_with_cursor(
                cursor=cursor,
                delivery_id=delivery_id,
                claim_token=claim_token,
                error_code="ProcessingTimeout",
                retry_delay=retry_delay
            )

    # ========================================================
    # DELIVERY STATUS COUNTS
    # ========================================================

    @staticmethod
    def get_delivery_status_counts(
        user_id=None,
        channel=None,
        connection=None
    ):
        """
        Retrieve delivery lifecycle counts for trusted
        server-side reporting operations.

        Administrative authorization must be enforced
        by the calling Logic function.
        """

        counts = {
            status: 0
            for status in DELIVERY_STATUSES
        }

        conditions = []
        parameters = []

        if user_id is not None:

            User.validate_user_id(
                user_id
            )

            conditions.append(
                "n.user_id = %s"
            )

            parameters.append(
                user_id
            )

        if channel is not None:

            Notification.validate_delivery_channel(
                channel
            )

            conditions.append(
                "d.channel = %s"
            )

            parameters.append(
                channel
            )

        where_clause = ""

        if conditions:

            where_clause = (
                " WHERE "
                + " AND ".join(conditions)
            )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    d.delivery_status,
                    COUNT(*)
                FROM notification_deliveries d
                JOIN notifications n
                  ON n.id = d.notification_id
                {where_clause}
                GROUP BY d.delivery_status
            """, tuple(parameters))

            for status, count in cursor.fetchall():

                counts[status] = count

        return counts


# ============================================================
# END OF NOTIFICATION MODEL
# ============================================================