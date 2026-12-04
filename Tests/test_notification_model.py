import inspect
import unittest

from datetime import datetime
from unittest.mock import Mock, patch

from Model.notification_model import (
    Notification,
    ClaimedDelivery,
    NOTIFICATION_TYPES,
    NOTIFICATION_CHANNELS,
    DELIVERY_CHANNELS,
    DELIVERY_STATUSES,
    DELIVERY_ERROR_CODES,
    MAX_DELIVERY_ATTEMPTS,
    MAX_NOTIFICATION_TITLE_LENGTH,
    MAX_NOTIFICATION_MESSAGE_BYTES,
    MAX_PROVIDER_MESSAGE_ID_LENGTH
)


# ============================================================
# NOTIFICATION CONFIGURATION TESTS
# ============================================================

class TestNotificationConfiguration(unittest.TestCase):

    def test_notification_types(self):

        self.assertEqual(
            len(NOTIFICATION_TYPES),
            9
        )

        for notification_type in NOTIFICATION_TYPES:

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertEqual(
                    Notification.validate_notification_type(
                        notification_type
                    ),
                    notification_type
                )

    def test_notification_channels(self):

        self.assertEqual(
            NOTIFICATION_CHANNELS,
            ("InApp", "Email", "SMS")
        )

    def test_delivery_channels(self):

        self.assertEqual(
            DELIVERY_CHANNELS,
            ("Email", "SMS")
        )

    def test_delivery_statuses(self):

        self.assertEqual(
            DELIVERY_STATUSES,
            (
                "Pending",
                "Processing",
                "Sent",
                "Failed",
                "Cancelled"
            )
        )

    def test_delivery_attempt_limit(self):

        self.assertEqual(
            MAX_DELIVERY_ATTEMPTS,
            5
        )


# ============================================================
# NOTIFICATION VALIDATION TESTS
# ============================================================

class TestNotificationValidation(unittest.TestCase):

    def test_valid_notification_ids(self):

        for notification_id in (1, 100, 999999):

            with self.subTest(
                notification_id=notification_id
            ):

                self.assertEqual(
                    Notification.validate_notification_id(
                        notification_id
                    ),
                    notification_id
                )

    def test_invalid_notification_ids(self):

        for value in (
            None, True, False, 0, -1, "1", 1.5
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    Notification.validate_notification_id(
                        value
                    )

    def test_valid_delivery_ids(self):

        self.assertEqual(
            Notification.validate_delivery_id(1),
            1
        )

    def test_invalid_delivery_ids(self):

        for value in (
            None, True, False, 0, -1, "1", 1.5
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    Notification.validate_delivery_id(
                        value
                    )

    def test_valid_event_ids(self):

        self.assertIsNone(
            Notification.validate_event_id(None)
        )

        self.assertEqual(
            Notification.validate_event_id(1),
            1
        )

    def test_invalid_event_ids(self):

        for value in (
            True, False, 0, -1, "1", 1.5
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    Notification.validate_event_id(
                        value
                    )

    def test_valid_title(self):

        self.assertEqual(
            Notification.validate_title(
                "  Test notification  "
            ),
            "Test notification"
        )

    def test_maximum_title_length(self):

        title = "A" * MAX_NOTIFICATION_TITLE_LENGTH

        self.assertEqual(
            Notification.validate_title(title),
            title
        )

    def test_invalid_titles(self):

        invalid_titles = (
            None,
            123,
            "",
            "   ",
            "Invalid\nTitle",
            "Invalid\rTitle",
            "Invalid\x00Title",
            "A" * (
                MAX_NOTIFICATION_TITLE_LENGTH + 1
            )
        )

        for title in invalid_titles:

            with self.subTest(title=title):

                with self.assertRaises(ValueError):

                    Notification.validate_title(title)

    def test_valid_message(self):

        self.assertEqual(
            Notification.validate_message(
                "  Test message  "
            ),
            "Test message"
        )

    def test_multiline_message(self):

        message = (
            "First line\n"
            "Second line"
        )

        self.assertEqual(
            Notification.validate_message(message),
            message
        )

    def test_maximum_message_length(self):

        message = (
            "A" * MAX_NOTIFICATION_MESSAGE_BYTES
        )

        self.assertEqual(
            Notification.validate_message(message),
            message
        )

    def test_message_utf8_byte_limit(self):

        valid_message = (
            "é" * (
                MAX_NOTIFICATION_MESSAGE_BYTES // 2
            )
        )

        self.assertEqual(
            Notification.validate_message(
                valid_message
            ),
            valid_message
        )

        invalid_message = valid_message + "é"

        with self.assertRaises(ValueError):

            Notification.validate_message(
                invalid_message
            )

    def test_invalid_messages(self):

        for message in (
            None,
            123,
            "",
            "   ",
            "Invalid\x00Message",
            "A" * (
                MAX_NOTIFICATION_MESSAGE_BYTES + 1
            )
        ):

            with self.subTest(
                message_length=(
                    len(message)
                    if isinstance(message, str)
                    else None
                )
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_message(
                        message
                    )

    def test_custom_notification_types(self):

        for notification_type in (
            "Custom",
            "Inventory.LowStock",
            "Account_Update",
            "Event-Reminder",
            "System123",
            "A" * 50
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertEqual(
                    Notification.validate_notification_type(
                        notification_type
                    ),
                    notification_type
                )

    def test_invalid_notification_types(self):

        for notification_type in (
            None,
            123,
            "",
            " ",
            "1System",
            "System Alert",
            "System/Alert",
            "System;Alert",
            "A" * 51
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_notification_type(
                        notification_type
                    )

    def test_valid_channels(self):

        for channel in NOTIFICATION_CHANNELS:

            with self.subTest(channel=channel):

                self.assertEqual(
                    Notification.validate_channel(
                        channel
                    ),
                    channel
                )

    def test_invalid_channels(self):

        for channel in (
            None,
            "",
            "Phone",
            "Push",
            "email",
            "sms"
        ):

            with self.subTest(channel=channel):

                with self.assertRaises(ValueError):

                    Notification.validate_channel(
                        channel
                    )

    def test_valid_delivery_channels(self):

        for channel in DELIVERY_CHANNELS:

            with self.subTest(channel=channel):

                self.assertEqual(
                    Notification.validate_delivery_channel(
                        channel
                    ),
                    channel
                )

    def test_invalid_delivery_channels(self):

        for channel in (
            None,
            "",
            "InApp",
            "Phone",
            "Push",
            "email"
        ):

            with self.subTest(channel=channel):

                with self.assertRaises(ValueError):

                    Notification.validate_delivery_channel(
                        channel
                    )

    def test_valid_delivery_statuses(self):

        for status in DELIVERY_STATUSES:

            with self.subTest(status=status):

                self.assertEqual(
                    Notification.validate_delivery_status(
                        status
                    ),
                    status
                )

    def test_invalid_delivery_statuses(self):

        for status in (
            None,
            "",
            "Delivered",
            "Queued",
            "pending",
            "sent"
        ):

            with self.subTest(status=status):

                with self.assertRaises(ValueError):

                    Notification.validate_delivery_status(
                        status
                    )

    def test_valid_boolean_values(self):

        for value, expected in (
            (True, True),
            (False, False),
            (1, True),
            (0, False)
        ):

            with self.subTest(value=value):

                self.assertIs(
                    Notification.validate_boolean(
                        value,
                        "Test field"
                    ),
                    expected
                )

    def test_invalid_boolean_values(self):

        for value in (
            None,
            2,
            -1,
            "True",
            "False",
            "1",
            1.0,
            []
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    Notification.validate_boolean(
                        value,
                        "Test field"
                    )

    def test_valid_channel_collections(self):

        for channels in (
            ["Email", "InApp", "SMS"],
            ("SMS", "Email", "InApp"),
            {"Email", "SMS", "InApp"},
            frozenset(
                ("SMS", "InApp", "Email")
            )
        ):

            with self.subTest(channels=channels):

                self.assertEqual(
                    Notification.validate_channels(
                        channels
                    ),
                    NOTIFICATION_CHANNELS
                )

    def test_duplicate_channels_removed(self):

        self.assertEqual(
            Notification.validate_channels(
                ["SMS", "Email", "SMS", "Email"]
            ),
            ("Email", "SMS")
        )

    def test_empty_channel_collection(self):

        self.assertEqual(
            Notification.validate_channels([]),
            ()
        )

    def test_invalid_channel_collections(self):

        for channels in (
            None,
            "Email",
            123,
            {"Email": True},
            ["Email", "Phone"]
        ):

            with self.subTest(channels=channels):

                with self.assertRaises(ValueError):

                    Notification.validate_channels(
                        channels
                    )

    def test_valid_pagination(self):

        for limit, offset in (
            (1, 0),
            (100, 0),
            (500, 1000)
        ):

            with self.subTest(
                limit=limit,
                offset=offset
            ):

                Notification.validate_pagination(
                    limit,
                    offset
                )

    def test_invalid_pagination(self):

        for limit, offset in (
            (0, 0),
            (-1, 0),
            (501, 0),
            (True, 0),
            ("100", 0),
            (100, -1),
            (100, False),
            (100, "0"),
            (100, 1.5)
        ):

            with self.subTest(
                limit=limit,
                offset=offset
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_pagination(
                        limit,
                        offset
                    )

    def test_valid_provider_message_id(self):

        self.assertIsNone(
            Notification.validate_provider_message_id(
                None
            )
        )

        self.assertEqual(
            Notification.validate_provider_message_id(
                "  provider-message-123  "
            ),
            "provider-message-123"
        )

    def test_maximum_provider_message_id_length(self):

        provider_message_id = (
            "A" * MAX_PROVIDER_MESSAGE_ID_LENGTH
        )

        self.assertEqual(
            Notification.validate_provider_message_id(
                provider_message_id
            ),
            provider_message_id
        )

    def test_invalid_provider_message_ids(self):

        for provider_message_id in (
            123,
            "",
            "   ",
            "Invalid\nID",
            "Invalid\rID",
            "Invalid\x00ID",
            "Invalid\x7fID",
            "A" * (
                MAX_PROVIDER_MESSAGE_ID_LENGTH + 1
            )
        ):

            with self.subTest(
                provider_message_id=provider_message_id
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_provider_message_id(
                        provider_message_id
                    )

    def test_valid_delivery_error_codes(self):

        for error_code in DELIVERY_ERROR_CODES:

            with self.subTest(
                error_code=error_code
            ):

                self.assertEqual(
                    Notification.validate_error_code(
                        error_code
                    ),
                    error_code
                )

    def test_invalid_delivery_error_codes(self):

        for error_code in (
            None,
            "",
            "UnknownProviderError",
            "Raw provider exception",
            "recipient@example.com"
        ):

            with self.subTest(
                error_code=error_code
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_error_code(
                        error_code
                    )


# ============================================================
# NOTIFICATION OBJECT TESTS
# ============================================================

class TestNotificationObject(unittest.TestCase):

    def test_default_notification_values(self):

        notification = Notification(
            user_id=1,
            title="Test title",
            message="Test message"
        )

        self.assertEqual(
            notification.notification_type,
            "System"
        )

        self.assertIsNone(
            notification.event_id
        )

        self.assertIsNone(
            notification.id
        )

    def test_notification_validation(self):

        notification = Notification(
            user_id=1,
            title="  Test title  ",
            message="  Test message  ",
            notification_type="Inventory",
            event_id=1
        )

        notification.validate()

        self.assertEqual(
            notification.title,
            "Test title"
        )

        self.assertEqual(
            notification.message,
            "Test message"
        )

    def test_invalid_notification_user(self):

        notification = Notification(
            user_id=0,
            title="Test title",
            message="Test message"
        )

        with self.assertRaises(ValueError):

            notification.validate()

    def test_notification_repr_protection(self):

        notification = Notification(
            user_id=1,
            title="PRIVATE_TITLE",
            message="PRIVATE_MESSAGE"
        )

        representation = repr(notification)

        self.assertNotIn(
            "PRIVATE_TITLE",
            representation
        )

        self.assertNotIn(
            "PRIVATE_MESSAGE",
            representation
        )

    def test_existing_notification_cannot_be_saved(self):

        notification = Notification(
            user_id=1,
            title="Test title",
            message="Test message",
            id=1
        )

        with patch(
            "Model.notification_model.user_cursor"
        ) as mock_cursor:

            with self.assertRaises(ValueError):

                notification.save()

            mock_cursor.assert_not_called()

    def test_create_delegates_to_save(self):

        with patch.object(
            Notification,
            "save",
            autospec=True,
            return_value=100
        ) as mock_save:

            result = Notification.create(
                user_id=1,
                title="Test title",
                message="Test message",
                notification_type="Inventory",
                channels=("InApp",)
            )

            self.assertEqual(
                result,
                100
            )

            notification = (
                mock_save.call_args.args[0]
            )

            self.assertEqual(
                notification.user_id,
                1
            )

            self.assertEqual(
                notification.notification_type,
                "Inventory"
            )

            self.assertEqual(
                mock_save.call_args.kwargs,
                {
                    "channels": ("InApp",),
                    "connection": None
                }
            )


# ============================================================
# NOTIFICATION CHANNEL ELIGIBILITY TESTS
# ============================================================

class TestNotificationEligibility(unittest.TestCase):

    def setUp(self):

        verified_at = datetime(
            2026, 1, 1, 12, 0, 0
        )

        self.context = {
            "account": {
                "id": 1,
                "account_status": "Active",
                "email": "test@example.com",
                "email_verified_at": verified_at
            },
            "profile": {
                "phone": "+12025550123",
                "phone_verified_at": verified_at
            },
            "preferences": {
                "in_app_notifications": True,
                "email_notifications": True,
                "sms_notifications": True,
                "event_notifications": True
            }
        }

    def get_channels(
        self,
        notification_type="System",
        event_id=None
    ):

        cursor = Mock()

        cursor.fetchone.return_value = {
            "notify_enabled": True
        }

        return Notification._get_eligible_channels(
            self.context,
            notification_type,
            event_id,
            cursor=cursor
        )

    def test_all_channels_eligible(self):

        self.assertEqual(
            self.get_channels(),
            ("InApp", "Email", "SMS")
        )

    def test_default_notification_preferences(self):

        self.context["preferences"].update({
            "in_app_notifications": True,
            "email_notifications": False,
            "sms_notifications": False,
            "event_notifications": False
        })

        self.assertEqual(
            self.get_channels(),
            ("InApp",)
        )

    def test_all_channels_disabled(self):

        self.context["preferences"].update({
            "in_app_notifications": False,
            "email_notifications": False,
            "sms_notifications": False
        })

        self.assertEqual(
            self.get_channels(),
            ()
        )

    def test_in_app_notifications_disabled(self):

        self.context["preferences"][
            "in_app_notifications"
        ] = False

        self.assertEqual(
            self.get_channels(),
            ("Email", "SMS")
        )

    def test_email_notifications_disabled(self):

        self.context["preferences"][
            "email_notifications"
        ] = False

        self.assertEqual(
            self.get_channels(),
            ("InApp", "SMS")
        )

    def test_sms_notifications_disabled(self):

        self.context["preferences"][
            "sms_notifications"
        ] = False

        self.assertEqual(
            self.get_channels(),
            ("InApp", "Email")
        )

    def test_unverified_email(self):

        self.context["account"][
            "email_verified_at"
        ] = None

        self.assertEqual(
            self.get_channels(),
            ("InApp", "SMS")
        )

    def test_missing_email(self):

        for email in (None, "", "   "):

            with self.subTest(email=email):

                self.context["account"][
                    "email"
                ] = email

                self.assertEqual(
                    self.get_channels(),
                    ("InApp", "SMS")
                )

    def test_unverified_phone(self):

        self.context["profile"][
            "phone_verified_at"
        ] = None

        self.assertEqual(
            self.get_channels(),
            ("InApp", "Email")
        )

    def test_missing_phone(self):

        for phone in (None, "", "   "):

            with self.subTest(phone=phone):

                self.context["profile"][
                    "phone"
                ] = phone

                self.assertEqual(
                    self.get_channels(),
                    ("InApp", "Email")
                )

    def test_missing_profile(self):

        self.context["profile"] = None

        self.assertEqual(
            self.get_channels(),
            ("InApp", "Email")
        )

    def test_missing_preferences(self):

        self.context["preferences"] = None

        self.assertEqual(
            self.get_channels(),
            ()
        )

    def test_missing_recipient_context(self):

        self.assertEqual(
            Notification._get_eligible_channels(
                None,
                "System"
            ),
            ()
        )

    def test_inactive_account_statuses(self):

        for account_status in (
            "Pending",
            "Suspended",
            "Rejected",
            "Disabled"
        ):

            with self.subTest(
                account_status=account_status
            ):

                self.context["account"][
                    "account_status"
                ] = account_status

                self.assertEqual(
                    self.get_channels(),
                    ()
                )

    def test_event_notification_classification(self):

        for notification_type in (
            "Events",
            "events",
            "EVENTS",
            "EvEnTs"
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertTrue(
                    Notification._is_event_notification(
                        notification_type,
                        None
                    )
                )

        self.assertTrue(
            Notification._is_event_notification(
                "System",
                1
            )
        )

        self.assertFalse(
            Notification._is_event_notification(
                "System",
                None
            )
        )

    def test_event_notifications_enabled(self):

        self.assertEqual(
            self.get_channels(
                notification_type="Events",
                event_id=1
            ),
            ("InApp", "Email", "SMS")
        )

    def test_event_category_disabled(self):

        cursor = Mock()

        cursor.fetchone.return_value = {
            "notify_enabled": False
        }

        self.assertEqual(
            Notification._get_eligible_channels(
                self.context,
                "Events",
                1,
                cursor=cursor
            ),
            ()
        )

        cursor.execute.assert_called_once()

    def test_missing_event(self):

        cursor = Mock()

        cursor.fetchone.return_value = None

        self.assertEqual(
            Notification._get_eligible_channels(
                self.context,
                "Events",
                1,
                cursor=cursor
            ),
            ()
        )

    def test_event_eligibility_requires_cursor(self):

        self.assertEqual(
            Notification._get_eligible_channels(
                self.context,
                "Events",
                1
            ),
            ()
        )

    def test_event_notifications_disabled(self):

        self.context["preferences"][
            "event_notifications"
        ] = False

        for notification_type in (
            "Events",
            "events",
            "EVENTS"
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertEqual(
                    self.get_channels(
                        notification_type,
                        event_id=1
                    ),
                    ()
                )

    def test_event_id_requires_event_subscription(self):

        self.context["preferences"][
            "event_notifications"
        ] = False

        self.assertEqual(
            self.get_channels(
                notification_type="System",
                event_id=1
            ),
            ()
        )

    def test_event_preference_requires_explicit_opt_in(self):

        cursor = Mock()

        cursor.fetchone.return_value = {
            "notify_enabled": False
        }

        self.assertEqual(
            Notification._get_eligible_channels(
                self.context,
                "Events",
                1,
                cursor=cursor,
                lock_event=True
            ),
            ()
        )

        query, parameters = cursor.execute.call_args.args

        self.assertIn(
            "COALESCE(es.notify_enabled, ep.notify_enabled, FALSE)",
            query
        )

        self.assertIn(
            "FOR SHARE",
            query
        )

        self.assertEqual(
            parameters,
            (1, 1, 1)
        )

    def test_event_notification_requires_event_id(self):

        cursor = Mock()

        for notification_type in (
            "Events",
            "events",
            "EVENTS"
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertEqual(
                    Notification._get_eligible_channels(
                        self.context,
                        notification_type,
                        cursor=cursor
                    ),
                    ()
                )

        cursor.execute.assert_not_called()

    def test_event_opt_in_respects_channel_preferences(self):

        self.context["preferences"].update({
            "email_notifications": False,
            "sms_notifications": False
        })

        self.assertEqual(
            self.get_channels(
                notification_type="Events",
                event_id=1
            ),
            ("InApp",)
        )

    def test_event_id_requires_category_opt_in(self):

        cursor = Mock()

        cursor.fetchone.return_value = {
            "notify_enabled": False
        }

        self.assertEqual(
            Notification._get_eligible_channels(
                self.context,
                "System",
                1,
                cursor=cursor
            ),
            ()
        )

    def test_non_event_notifications_remain_eligible(self):

        self.context["preferences"][
            "event_notifications"
        ] = False

        self.assertEqual(
            self.get_channels(
                notification_type="Inventory"
            ),
            ("InApp", "Email", "SMS")
        )


# ============================================================
# NOTIFICATION FILTER TESTS
# ============================================================

class TestNotificationFilters(unittest.TestCase):

    def test_default_user_filters(self):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=1
            )
        )

        self.assertIn(
            "n.user_id = %s",
            where_clause
        )

        self.assertIn(
            "n.in_app_visible = TRUE",
            where_clause
        )

        self.assertNotIn(
            "n.is_read = FALSE",
            where_clause
        )

        self.assertEqual(
            parameters,
            [1]
        )

    def test_unread_only_filter(self):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=1,
                unread_only=True
            )
        )

        self.assertIn(
            "n.is_read = FALSE",
            where_clause
        )

        self.assertEqual(
            parameters,
            [1]
        )

    def test_notification_type_filter(self):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=1,
                notification_type="Inventory"
            )
        )

        self.assertIn(
            "n.notification_type = %s",
            where_clause
        )

        self.assertNotIn(
            "Inventory",
            where_clause
        )

        self.assertEqual(
            parameters,
            [1, "Inventory"]
        )

    def test_event_id_filter(self):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=1,
                event_id=10
            )
        )

        self.assertIn(
            "n.event_id = %s",
            where_clause
        )

        self.assertEqual(
            parameters,
            [1, 10]
        )

    def test_combined_filters(self):

        where_clause, parameters = (
            Notification._build_user_filters(
                user_id=1,
                unread_only=True,
                notification_type="Events",
                event_id=10
            )
        )

        for condition in (
            "n.user_id = %s",
            "n.in_app_visible = TRUE",
            "n.is_read = FALSE",
            "n.notification_type = %s",
            "n.event_id = %s"
        ):

            self.assertIn(
                condition,
                where_clause
            )

        self.assertEqual(
            parameters,
            [1, "Events", 10]
        )

    def test_invalid_user_filter(self):

        with self.assertRaises(ValueError):

            Notification._build_user_filters(
                user_id=0
            )

    def test_invalid_unread_filter(self):

        with self.assertRaises(ValueError):

            Notification._build_user_filters(
                user_id=1,
                unread_only="True"
            )

    def test_invalid_notification_type_filter(self):

        with self.assertRaises(ValueError):

            Notification._build_user_filters(
                user_id=1,
                notification_type="Invalid Type"
            )

    def test_invalid_event_filter(self):

        with self.assertRaises(ValueError):

            Notification._build_user_filters(
                user_id=1,
                event_id=-1
            )


# ============================================================
# DELIVERY CLAIM TOKEN TESTS
# ============================================================

class TestDeliveryClaimTokens(unittest.TestCase):

    def test_claim_token_generation(self):

        claim_token = (
            Notification.generate_claim_token()
        )

        self.assertIsInstance(
            claim_token,
            str
        )

        self.assertEqual(
            len(claim_token),
            64
        )

        self.assertRegex(
            claim_token,
            r"^[a-f0-9]{64}$"
        )

    def test_claim_token_uniqueness(self):

        claim_tokens = {
            Notification.generate_claim_token()
            for _ in range(100)
        }

        self.assertEqual(
            len(claim_tokens),
            100
        )

    def test_valid_claim_token(self):

        claim_token = "a" * 64

        self.assertEqual(
            Notification.validate_claim_token(
                claim_token
            ),
            claim_token
        )

    def test_invalid_claim_tokens(self):

        for claim_token in (
            None,
            123,
            "",
            "a" * 63,
            "a" * 65,
            "A" * 64,
            "g" * 64,
            " " + ("a" * 64)
        ):

            with self.subTest(
                claim_token=claim_token
            ):

                with self.assertRaises(ValueError):

                    Notification.validate_claim_token(
                        claim_token
                    )

    def test_matching_processing_claim(self):

        claim_token = "a" * 64

        delivery = {
            "delivery_status": "Processing",
            "claim_token": claim_token
        }

        self.assertTrue(
            Notification._claim_matches(
                delivery,
                claim_token
            )
        )

    def test_stale_processing_claim(self):

        delivery = {
            "delivery_status": "Processing",
            "claim_token": "a" * 64
        }

        self.assertFalse(
            Notification._claim_matches(
                delivery,
                "b" * 64
            )
        )

    def test_missing_stored_claim_token(self):

        delivery = {
            "delivery_status": "Processing",
            "claim_token": None
        }

        self.assertFalse(
            Notification._claim_matches(
                delivery,
                "a" * 64
            )
        )

    def test_non_processing_claim_rejected(self):

        for status in (
            "Pending",
            "Sent",
            "Failed",
            "Cancelled"
        ):

            with self.subTest(status=status):

                delivery = {
                    "delivery_status": status,
                    "claim_token": "a" * 64
                }

                self.assertFalse(
                    Notification._claim_matches(
                        delivery,
                        "a" * 64
                    )
                )


# ============================================================
# CLAIMED DELIVERY RESULT TESTS
# ============================================================

class TestClaimedDelivery(unittest.TestCase):

    def setUp(self):

        self.claimed_delivery = ClaimedDelivery(
            id=1,
            notification_id=1,
            user_id=1,
            channel="Email",
            claim_token="a" * 64,
            recipient="private@example.com",
            title="PRIVATE_TITLE",
            message="PRIVATE_MESSAGE",
            notification_type="System",
            event_id=None,
            attempt_count=1,
            processing_started_at=datetime(
                2026, 1, 1, 12, 0, 0
            )
        )

    def test_claimed_delivery_values(self):

        self.assertEqual(
            self.claimed_delivery.id,
            1
        )

        self.assertEqual(
            self.claimed_delivery.channel,
            "Email"
        )

        self.assertEqual(
            self.claimed_delivery.attempt_count,
            1
        )

    def test_claimed_delivery_is_immutable(self):

        with self.assertRaises(AttributeError):

            self.claimed_delivery.attempt_count = 2

    def test_claimed_delivery_repr_protection(self):

        representation = repr(
            self.claimed_delivery
        )

        for sensitive_value in (
            "a" * 64,
            "private@example.com",
            "PRIVATE_TITLE",
            "PRIVATE_MESSAGE"
        ):

            self.assertNotIn(
                sensitive_value,
                representation
            )


# ============================================================
# DELIVERY RETRY TESTS
# ============================================================

class TestDeliveryRetry(unittest.TestCase):

    def test_retry_delay_schedule(self):

        expected_delays = {
            1: 60,
            2: 120,
            3: 240,
            4: 480,
            5: None
        }

        for attempt_count, expected_delay in (
            expected_delays.items()
        ):

            with self.subTest(
                attempt_count=attempt_count
            ):

                self.assertEqual(
                    Notification.get_retry_delay_seconds(
                        attempt_count
                    ),
                    expected_delay
                )

    def test_retry_attempt_limit(self):

        for attempt_count in (
            MAX_DELIVERY_ATTEMPTS,
            MAX_DELIVERY_ATTEMPTS + 1,
            100
        ):

            with self.subTest(
                attempt_count=attempt_count
            ):

                self.assertIsNone(
                    Notification.get_retry_delay_seconds(
                        attempt_count
                    )
                )

    def test_invalid_retry_attempt_counts(self):

        for attempt_count in (
            None,
            True,
            False,
            0,
            -1,
            "1",
            1.5
        ):

            with self.subTest(
                attempt_count=attempt_count
            ):

                with self.assertRaises(ValueError):

                    Notification.get_retry_delay_seconds(
                        attempt_count
                    )

    def test_failed_delivery_retry_default(self):

        signature = inspect.signature(
            Notification.mark_delivery_failed
        )

        self.assertIs(
            signature.parameters[
                "retryable"
            ].default,
            False
        )

    def test_abandoned_delivery_retry_default(self):

        signature = inspect.signature(
            Notification.recover_abandoned_delivery
        )

        self.assertIs(
            signature.parameters[
                "retryable"
            ].default,
            False
        )


# ============================================================
# NOTIFICATION TRANSACTION REQUIREMENT TESTS
# ============================================================

class TestNotificationTransactions(unittest.TestCase):

    def test_missing_transaction(self):

        with self.assertRaises(RuntimeError):

            Notification._require_transaction(
                None
            )

    def test_inactive_transaction(self):

        connection = Mock()

        connection.in_transaction = False

        with self.assertRaises(RuntimeError):

            Notification._require_transaction(
                connection
            )

    def test_active_transaction(self):

        connection = Mock()

        connection.in_transaction = True

        Notification._require_transaction(
            connection
        )

    def test_lifecycle_operations_require_transaction(self):

        claim_token = "a" * 64

        operations = (
            (
                Notification.claim_delivery,
                (1,),
                {}
            ),
            (
                Notification.validate_delivery_claim,
                (
                    1,
                    claim_token,
                    "test@example.com"
                ),
                {}
            ),
            (
                Notification.mark_delivery_sent,
                (1, claim_token),
                {}
            ),
            (
                Notification.mark_delivery_failed,
                (
                    1,
                    claim_token,
                    "NetworkError"
                ),
                {}
            ),
            (
                Notification.cancel_delivery,
                (1,),
                {}
            ),
            (
                Notification.cancel_user_deliveries,
                (1,),
                {}
            ),
            (
                Notification.recover_abandoned_delivery,
                (1,),
                {}
            )
        )

        inactive_connection = Mock()

        inactive_connection.in_transaction = False

        with patch(
            "Model.notification_model.user_cursor"
        ) as mock_cursor:

            for operation, args, kwargs in operations:

                for connection in (
                    None,
                    inactive_connection
                ):

                    with self.subTest(
                        operation=operation.__name__,
                        connection=connection
                    ):

                        with self.assertRaises(
                            RuntimeError
                        ):

                            operation(
                                *args,
                                connection=connection,
                                **kwargs
                            )

            mock_cursor.assert_not_called()


# ============================================================
# TEST EXECUTION
# ============================================================

if __name__ == "__main__":

    unittest.main(verbosity=2)