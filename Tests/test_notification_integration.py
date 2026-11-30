import secrets
import unittest

from Database.database import (
    get_connection,
    get_database_config,
    is_test_mode,
    TEST_DATABASE_NAME
)

from Model.user_model import User
from Model.user_profile_model import UserProfile
from Model.user_preferences_model import UserPreferences
from Model.user_event_preferences_model import UserEventPreferences

from Model.notification_model import (
    Notification,
    ClaimedDelivery,
    MAX_DELIVERY_ATTEMPTS,
    PROCESSING_TIMEOUT_SECONDS
)


# ============================================================
# INTEGRATION TEST CONFIGURATION
# ============================================================

TEST_DATABASE_USER = "acm_test_user"

TEST_NOTIFICATION_TITLE = "Integration Test Notification"

TEST_NOTIFICATION_MESSAGE = (
    "This notification was created for integration testing."
)


# ============================================================
# NOTIFICATION INTEGRATION TEST BASE
# ============================================================

@unittest.skipUnless(
    is_test_mode(),
    "Notification integration tests require ACM_TEST_MODE=1."
)
class NotificationIntegrationTestBase(unittest.TestCase):

    # ========================================================
    # TEST SETUP
    # ========================================================

    def setUp(self):

        self.connection = None
        self.cursor = None

        self.addCleanup(
            self.cleanup_database
        )

        self.validate_test_configuration()

        self.connection = get_connection()

        self.cursor = self.connection.cursor(
            buffered=True,
            dictionary=True
        )

        self.validate_test_connection()

        self.connection.rollback()

        self.connection.start_transaction()

        self.user_id = self.create_test_user()

        self.other_user_id = self.create_test_user()

    # ========================================================
    # DATABASE SAFETY VALIDATION
    # ========================================================

    def validate_test_configuration(self):

        self.assertTrue(
            is_test_mode()
        )

        config = get_database_config()

        self.assertEqual(
            config["database"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            TEST_DATABASE_NAME,
            "acm_test_database"
        )

        self.assertEqual(
            config["user"],
            TEST_DATABASE_USER
        )

    def validate_test_connection(self):

        self.cursor.execute("""
            SELECT
                DATABASE() AS database_name,
                CURRENT_USER() AS database_user
        """)

        record = self.cursor.fetchone()

        self.assertEqual(
            record["database_name"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            record["database_user"],
            f"{TEST_DATABASE_USER}@localhost"
        )

        self.cursor.execute("""
            SHOW GRANTS
        """)

        grants = [
            next(iter(record.values()))
            for record in self.cursor.fetchall()
        ]

        self.assertEqual(
            len(grants),
            2,
            "Unexpected test database privileges."
        )

        normalized_grants = [
            grant.replace("\\_", "_").lower()
            for grant in grants
        ]

        self.assertTrue(
            any(
                grant.startswith(
                    "grant usage on *.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertTrue(
            any(
                grant.startswith(
                    "grant all privileges on "
                    "`acm_test_database`.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertFalse(
            any(
                "with grant option" in grant
                for grant in normalized_grants
            )
        )

    # ========================================================
    # TEST CLEANUP
    # ========================================================

    def cleanup_database(self):

        try:

            if self.connection is not None:

                if self.connection.is_connected():

                    self.connection.rollback()

        finally:

            try:

                if self.cursor is not None:

                    self.cursor.close()

            finally:

                if self.connection is not None:

                    self.connection.close()

    # ========================================================
    # TEST USER FIXTURE
    # ========================================================

    def create_test_user(
        self,
        account_status="Active"
    ):

        identifier = secrets.token_hex(12)

        username = (
            f"notification_test_{identifier}"
        )

        email = (
            f"{username}@example.com"
        )

        self.cursor.execute("""
            INSERT INTO users (
                username,
                email,
                password_hash,
                account_status,
                email_verified_at
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                UTC_TIMESTAMP()
            )
        """, (
            username,
            email,
            "integration-test-not-a-valid-password-hash",
            account_status
        ))

        user_id = self.cursor.lastrowid

        self.cursor.execute("""
            INSERT INTO user_profiles (
                user_id,
                first_name,
                last_name,
                phone,
                phone_verified_at
            )
            VALUES (
                %s,
                'Notification',
                'Test',
                '+12025550123',
                UTC_TIMESTAMP()
            )
        """, (
            user_id,
        ))

        self.cursor.execute("""
            INSERT INTO user_preferences (
                user_id,
                in_app_notifications,
                email_notifications,
                sms_notifications,
                event_notifications
            )
            VALUES (
                %s,
                TRUE,
                TRUE,
                TRUE,
                TRUE
            )
        """, (
            user_id,
        ))

        return user_id

    # ========================================================
    # EVENT FIXTURE
    # ========================================================

    def create_event(self, opt_in=True):

        identifier = secrets.token_hex(12)

        self.cursor.execute("""
            INSERT INTO event_types (name, slug)
            VALUES (%s, %s)
        """, (
            f"Test {identifier}",
            f"test-{identifier}"
        ))

        event_type_id = self.cursor.lastrowid

        self.cursor.execute("""
            INSERT INTO events (type_id, location, event_date)
            VALUES (%s, %s, UTC_DATE())
        """, (
            event_type_id,
            "Integration Test Location"
        ))

        event_id = self.cursor.lastrowid

        if opt_in:

            UserEventPreferences.set_notification_preference(
                self.user_id,
                event_type_id,
                True,
                connection=self.connection
            )

        return event_type_id, event_id

    # ========================================================
    # NOTIFICATION FIXTURE
    # ========================================================

    def create_notification(
        self,
        user_id=None,
        channels=None,
        notification_type="System",
        event_id=None
    ):

        if user_id is None:

            user_id = self.user_id

        return Notification.create(
            user_id=user_id,
            title=TEST_NOTIFICATION_TITLE,
            message=TEST_NOTIFICATION_MESSAGE,
            notification_type=notification_type,
            event_id=event_id,
            channels=channels,
            connection=self.connection
        )

    # ========================================================
    # DELIVERY FIXTURE
    # ========================================================

    def create_delivery(
        self,
        channel="Email",
        user_id=None
    ):

        if user_id is None:

            user_id = self.user_id

        notification_id = self.create_notification(
            user_id=user_id,
            channels=(channel,)
        )

        self.assertIsNotNone(
            notification_id
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id=notification_id,
                user_id=user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            1
        )

        return deliveries[0]["id"]

    # ========================================================
    # DELIVERY RETRIEVAL HELPER
    # ========================================================

    def get_delivery(
        self,
        delivery_id,
        user_id=None
    ):

        if user_id is None:

            user_id = self.user_id

        return Notification.get_delivery_by_id(
            delivery_id=delivery_id,
            user_id=user_id,
            connection=self.connection
        )

    # ========================================================
    # DELIVERY CLAIM HELPER
    # ========================================================

    def claim_delivery(self, delivery_id):

        claim = Notification.claim_delivery(
            delivery_id=delivery_id,
            connection=self.connection
        )

        self.assertIsInstance(
            claim,
            ClaimedDelivery
        )

        return claim

    # ========================================================
    # RETRY TIMESTAMP HELPER
    # ========================================================

    def make_retry_due(self, delivery_id):

        self.cursor.execute("""
            UPDATE notification_deliveries
            SET next_attempt_at = GREATEST(
                created_at,
                COALESCE(
                    last_attempt_at,
                    created_at
                )
            )
            WHERE id = %s
              AND delivery_status = 'Failed'
              AND next_attempt_at IS NOT NULL
        """, (
            delivery_id,
        ))

    # ========================================================
    # PROCESSING TIMEOUT HELPER
    # ========================================================

    def expire_processing_claim(
        self,
        delivery_id
    ):

        self.cursor.execute("""
            UPDATE notification_deliveries
            SET
                created_at = TIMESTAMPADD(
                    SECOND,
                    %s,
                    UTC_TIMESTAMP()
                ),
                last_attempt_at = TIMESTAMPADD(
                    SECOND,
                    %s,
                    UTC_TIMESTAMP()
                ),
                processing_started_at = TIMESTAMPADD(
                    SECOND,
                    %s,
                    UTC_TIMESTAMP()
                )
            WHERE id = %s
              AND delivery_status = 'Processing'
        """, (
            -(PROCESSING_TIMEOUT_SECONDS + 120),
            -(PROCESSING_TIMEOUT_SECONDS + 60),
            -(PROCESSING_TIMEOUT_SECONDS + 60),
            delivery_id
        ))

        self.assertEqual(
            self.cursor.rowcount,
            1
        )


# ============================================================
# NOTIFICATION CREATION TESTS
# ============================================================

class TestNotificationCreation(
    NotificationIntegrationTestBase
):

    def test_create_all_channels(self):

        notification_id = (
            self.create_notification()
        )

        self.assertIsNotNone(
            notification_id
        )

        notification = Notification.get_by_id(
            notification_id=notification_id,
            user_id=self.user_id,
            connection=self.connection
        )

        self.assertIsNotNone(
            notification
        )

        self.assertTrue(
            notification["in_app_visible"]
        )

        self.assertFalse(
            notification["is_read"]
        )

        self.assertIsNone(
            notification["read_at"]
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id=notification_id,
                user_id=self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            2
        )

        self.assertEqual(
            {
                delivery["channel"]
                for delivery in deliveries
            },
            {"Email", "SMS"}
        )

        for delivery in deliveries:

            self.assertEqual(
                delivery["delivery_status"],
                "Pending"
            )

            self.assertEqual(
                delivery["attempt_count"],
                0
            )

    def test_create_in_app_only(self):

        notification_id = self.create_notification(
            channels=("InApp",)
        )

        notification = Notification.get_by_id(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertIsNotNone(
            notification
        )

        self.assertEqual(
            Notification.get_notification_deliveries(
                notification_id,
                self.user_id,
                connection=self.connection
            ),
            []
        )

    def test_create_external_only(self):

        notification_id = self.create_notification(
            channels=("Email", "SMS")
        )

        self.assertIsNotNone(
            notification_id
        )

        self.assertIsNone(
            Notification.get_by_id(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            SELECT
                in_app_visible,
                is_read,
                read_at
            FROM notifications
            WHERE id = %s
        """, (
            notification_id,
        ))

        record = self.cursor.fetchone()

        self.assertFalse(
            record["in_app_visible"]
        )

        self.assertFalse(
            record["is_read"]
        )

        self.assertIsNone(
            record["read_at"]
        )

    def test_no_eligible_channels(self):

        self.cursor.execute("""
            UPDATE user_preferences
            SET
                in_app_notifications = FALSE,
                email_notifications = FALSE,
                sms_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        self.assertIsNone(
            self.create_notification()
        )

        self.cursor.execute("""
            SELECT COUNT(*) AS total
            FROM notifications
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        self.assertEqual(
            self.cursor.fetchone()["total"],
            0
        )

    def test_empty_requested_channels(self):

        self.assertIsNone(
            self.create_notification(
                channels=()
            )
        )

    def test_duplicate_requested_channels(self):

        notification_id = self.create_notification(
            channels=("Email", "Email", "SMS")
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            2
        )

    def test_unverified_email_excluded(self):

        self.cursor.execute("""
            UPDATE users
            SET email_verified_at = NULL
            WHERE id = %s
        """, (
            self.user_id,
        ))

        notification_id = (
            self.create_notification()
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            1
        )

        self.assertEqual(
            deliveries[0]["channel"],
            "SMS"
        )

    def test_unverified_phone_excluded(self):

        self.cursor.execute("""
            UPDATE user_profiles
            SET phone_verified_at = NULL
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        notification_id = (
            self.create_notification()
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            1
        )

        self.assertEqual(
            deliveries[0]["channel"],
            "Email"
        )

    def test_inactive_account_excluded(self):

        self.cursor.execute("""
            UPDATE users
            SET account_status = 'Suspended'
            WHERE id = %s
        """, (
            self.user_id,
        ))

        self.assertIsNone(
            self.create_notification()
        )

    def test_event_subscription_disabled(self):

        _, event_id = self.create_event()

        self.cursor.execute("""
            UPDATE user_preferences
            SET event_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        for notification_type in (
            "Events",
            "events",
            "EVENTS"
        ):

            with self.subTest(
                notification_type=notification_type
            ):

                self.assertIsNone(
                    self.create_notification(
                        notification_type=notification_type,
                        event_id=event_id
                    )
                )

        self.assertIsNotNone(
            self.create_notification(
                notification_type="Inventory"
            )
        )

    def test_get_eligible_channels(self):

        self.assertEqual(
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            ),
            ("InApp", "Email", "SMS")
        )


# ============================================================
# NOTIFICATION OWNERSHIP AND VISIBILITY TESTS
# ============================================================

class TestNotificationOwnership(
    NotificationIntegrationTestBase
):

    def test_notification_ownership(self):

        notification_id = (
            self.create_notification()
        )

        self.assertIsNone(
            Notification.get_by_id(
                notification_id,
                self.other_user_id,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.mark_as_read(
                notification_id,
                self.other_user_id,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.mark_as_unread(
                notification_id,
                self.other_user_id,
                connection=self.connection
            )
        )

    def test_delivery_ownership(self):

        delivery_id = self.create_delivery()

        self.assertIsNone(
            self.get_delivery(
                delivery_id,
                self.other_user_id
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            Notification.get_notification_deliveries(
                delivery["notification_id"],
                self.other_user_id,
                connection=self.connection
            ),
            []
        )

    def test_external_notifications_excluded(self):

        visible_id = self.create_notification(
            channels=("InApp",)
        )

        external_id = self.create_notification(
            channels=("Email",)
        )

        notifications = (
            Notification.get_user_notifications(
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            [
                notification["id"]
                for notification in notifications
            ],
            [visible_id]
        )

        self.assertEqual(
            Notification.count_user_notifications(
                self.user_id,
                connection=self.connection
            ),
            1
        )

        self.assertFalse(
            Notification.mark_as_read(
                external_id,
                self.user_id,
                connection=self.connection
            )
        )

    def test_user_notification_isolation(self):

        own_id = self.create_notification(
            user_id=self.user_id
        )

        self.create_notification(
            user_id=self.other_user_id
        )

        records = (
            Notification.get_user_notifications(
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            [
                record["id"]
                for record in records
            ],
            [own_id]
        )

    def test_notification_pagination(self):

        notification_ids = [
            self.create_notification(
                channels=("InApp",)
            )
            for _ in range(3)
        ]

        first_page = (
            Notification.get_user_notifications(
                self.user_id,
                limit=2,
                offset=0,
                connection=self.connection
            )
        )

        second_page = (
            Notification.get_user_notifications(
                self.user_id,
                limit=2,
                offset=2,
                connection=self.connection
            )
        )

        self.assertEqual(
            [
                record["id"]
                for record in first_page
            ],
            notification_ids[::-1][:2]
        )

        self.assertEqual(
            [
                record["id"]
                for record in second_page
            ],
            notification_ids[::-1][2:]
        )

    def test_notification_type_filter(self):

        inventory_id = self.create_notification(
            notification_type="Inventory"
        )

        self.create_notification(
            notification_type="System"
        )

        records = (
            Notification.get_user_notifications(
                self.user_id,
                notification_type="Inventory",
                connection=self.connection
            )
        )

        self.assertEqual(
            [
                record["id"]
                for record in records
            ],
            [inventory_id]
        )


# ============================================================
# NOTIFICATION READ STATUS TESTS
# ============================================================

class TestNotificationReadStatus(
    NotificationIntegrationTestBase
):

    def test_mark_notification_read(self):

        notification_id = (
            self.create_notification()
        )

        self.assertTrue(
            Notification.mark_as_read(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        record = Notification.get_by_id(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertTrue(
            record["is_read"]
        )

        self.assertIsNotNone(
            record["read_at"]
        )

        self.assertGreaterEqual(
            record["read_at"],
            record["created_at"]
        )

    def test_mark_notification_read_idempotent(self):

        notification_id = (
            self.create_notification()
        )

        for _ in range(2):

            self.assertTrue(
                Notification.mark_as_read(
                    notification_id,
                    self.user_id,
                    connection=self.connection
                )
            )

        record = Notification.get_by_id(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        original_read_at = record["read_at"]

        self.assertTrue(
            Notification.mark_as_read(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        record = Notification.get_by_id(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertEqual(
            record["read_at"],
            original_read_at
        )

    def test_mark_notification_unread(self):

        notification_id = (
            self.create_notification()
        )

        Notification.mark_as_read(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertTrue(
            Notification.mark_as_unread(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        record = Notification.get_by_id(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertFalse(
            record["is_read"]
        )

        self.assertIsNone(
            record["read_at"]
        )

    def test_mark_all_notifications_read(self):

        for _ in range(3):

            self.create_notification(
                channels=("InApp",)
            )

        self.create_notification(
            channels=("Email",)
        )

        self.create_notification(
            user_id=self.other_user_id,
            channels=("InApp",)
        )

        updated_count = (
            Notification.mark_all_as_read(
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            updated_count,
            3
        )

        self.assertEqual(
            Notification.count_unread_notifications(
                self.user_id,
                connection=self.connection
            ),
            0
        )

        self.assertEqual(
            Notification.count_unread_notifications(
                self.other_user_id,
                connection=self.connection
            ),
            1
        )

        self.assertEqual(
            Notification.mark_all_as_read(
                self.user_id,
                connection=self.connection
            ),
            0
        )

    def test_unread_notification_counts(self):

        notification_id = (
            self.create_notification()
        )

        self.assertTrue(
            Notification.has_unread_notifications(
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            Notification.count_unread_notifications(
                self.user_id,
                connection=self.connection
            ),
            1
        )

        Notification.mark_as_read(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        self.assertFalse(
            Notification.has_unread_notifications(
                self.user_id,
                connection=self.connection
            )
        )


# ============================================================
# DELIVERY CLAIM TESTS
# ============================================================

class TestNotificationDeliveryClaims(
    NotificationIntegrationTestBase
):

    def test_pending_delivery_claim(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertEqual(
            claim.id,
            delivery_id
        )

        self.assertEqual(
            claim.user_id,
            self.user_id
        )

        self.assertEqual(
            claim.channel,
            "Email"
        )

        self.assertEqual(
            claim.attempt_count,
            1
        )

        self.assertEqual(
            len(claim.claim_token),
            64
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Processing"
        )

        self.assertIsNotNone(
            delivery["last_attempt_at"]
        )

        self.assertIsNotNone(
            delivery["processing_started_at"]
        )

        self.assertIsNone(
            delivery["next_attempt_at"]
        )

        self.assertNotIn(
            "claim_token",
            delivery
        )

    def test_duplicate_delivery_claim_rejected(self):

        delivery_id = self.create_delivery()

        self.claim_delivery(
            delivery_id
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            self.get_delivery(
                delivery_id
            )["attempt_count"],
            1
        )

    def test_sms_delivery_claim(self):

        delivery_id = self.create_delivery(
            channel="SMS"
        )

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertEqual(
            claim.channel,
            "SMS"
        )

        self.assertEqual(
            claim.recipient,
            "+12025550123"
        )

    def test_claim_revalidates_preferences(self):

        delivery_id = self.create_delivery()

        self.cursor.execute("""
            UPDATE user_preferences
            SET email_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            self.get_delivery(
                delivery_id
            )["delivery_status"],
            "Cancelled"
        )

    def test_current_claim_validation(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.validate_delivery_claim(
                delivery_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

    def test_incorrect_claim_token_rejected(self):

        delivery_id = self.create_delivery()

        self.claim_delivery(
            delivery_id
        )

        incorrect_token = (
            Notification.generate_claim_token()
        )

        self.assertFalse(
            Notification.validate_delivery_claim(
                delivery_id,
                incorrect_token,
                "test@example.com",
                connection=self.connection
            )
        )

    def test_changed_recipient_invalidates_claim(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        changed_email = (
            f"changed_{secrets.token_hex(12)}"
            "@example.com"
        )

        self.cursor.execute("""
            UPDATE users
            SET
                email = %s,
                email_verified_at = UTC_TIMESTAMP()
            WHERE id = %s
        """, (
            changed_email,
            self.user_id
        ))

        self.assertFalse(
            Notification.validate_delivery_claim(
                delivery_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            delivery["error_message"],
            "ContactChanged"
        )

    def test_eligible_delivery_queue(self):

        email_id = self.create_delivery(
            channel="Email"
        )

        sms_id = self.create_delivery(
            channel="SMS"
        )

        records = (
            Notification.get_eligible_deliveries(
                channel="Email",
                limit=500,
                connection=self.connection
            )
        )

        delivery_ids = {
            record["id"]
            for record in records
        }

        self.assertIn(
            email_id,
            delivery_ids
        )

        self.assertNotIn(
            sms_id,
            delivery_ids
        )

        self.claim_delivery(
            email_id
        )

        records = (
            Notification.get_eligible_deliveries(
                channel="Email",
                limit=500,
                connection=self.connection
            )
        )

        self.assertNotIn(
            email_id,
            {
                record["id"]
                for record in records
            }
        )


# ============================================================
# DELIVERY COMPLETION TESTS
# ============================================================

class TestNotificationDeliveryCompletion(
    NotificationIntegrationTestBase
):

    def test_mark_delivery_sent(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection,
                provider_message_id="test-provider-id"
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Sent"
        )

        self.assertIsNotNone(
            delivery["sent_at"]
        )

        self.assertIsNone(
            delivery["processing_started_at"]
        )

        self.assertIsNone(
            delivery["next_attempt_at"]
        )

        self.assertIsNone(
            delivery["error_message"]
        )

        self.assertEqual(
            delivery["provider_message_id"],
            "test-provider-id"
        )

        self.cursor.execute("""
            SELECT claim_token
            FROM notification_deliveries
            WHERE id = %s
        """, (
            delivery_id,
        ))

        self.assertIsNone(
            self.cursor.fetchone()["claim_token"]
        )

    def test_stale_completion_rejected(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.mark_delivery_failed(
                delivery_id,
                claim.claim_token,
                "NetworkError",
                connection=self.connection
            )
        )

    def test_sent_delivery_cannot_be_claimed(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        Notification.mark_delivery_sent(
            delivery_id,
            claim.claim_token,
            connection=self.connection
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )


# ============================================================
# DELIVERY FAILURE AND RETRY TESTS
# ============================================================

class TestNotificationDeliveryRetry(
    NotificationIntegrationTestBase
):

    def test_terminal_failure_default(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.mark_delivery_failed(
                delivery_id,
                claim.claim_token,
                "Timeout",
                connection=self.connection
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Failed"
        )

        self.assertIsNone(
            delivery["next_attempt_at"]
        )

        self.assertIsNone(
            delivery["processing_started_at"]
        )

        self.assertEqual(
            delivery["error_message"],
            "Timeout"
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

    def test_retryable_failure(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.mark_delivery_failed(
                delivery_id,
                claim.claim_token,
                "ProviderUnavailable",
                connection=self.connection,
                retryable=True
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Failed"
        )

        self.assertIsNotNone(
            delivery["next_attempt_at"]
        )

        self.assertGreaterEqual(
            (
                delivery["next_attempt_at"]
                - delivery["last_attempt_at"]
            ).total_seconds(),
            60
        )

    def test_retry_cannot_be_claimed_early(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        Notification.mark_delivery_failed(
            delivery_id,
            claim.claim_token,
            "RateLimited",
            connection=self.connection,
            retryable=True
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

    def test_due_retry_creates_new_claim(self):

        delivery_id = self.create_delivery()

        first_claim = self.claim_delivery(
            delivery_id
        )

        Notification.mark_delivery_failed(
            delivery_id,
            first_claim.claim_token,
            "ProviderUnavailable",
            connection=self.connection,
            retryable=True
        )

        self.make_retry_due(
            delivery_id
        )

        second_claim = self.claim_delivery(
            delivery_id
        )

        self.assertEqual(
            second_claim.attempt_count,
            2
        )

        self.assertNotEqual(
            first_claim.claim_token,
            second_claim.claim_token
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                first_claim.claim_token,
                connection=self.connection
            )
        )

        self.assertTrue(
            Notification.mark_delivery_sent(
                delivery_id,
                second_claim.claim_token,
                connection=self.connection
            )
        )

    def test_maximum_delivery_attempts(self):

        delivery_id = self.create_delivery()

        for attempt_count in range(
            1,
            MAX_DELIVERY_ATTEMPTS + 1
        ):

            with self.subTest(
                attempt_count=attempt_count
            ):

                claim = self.claim_delivery(
                    delivery_id
                )

                self.assertEqual(
                    claim.attempt_count,
                    attempt_count
                )

                self.assertTrue(
                    Notification.mark_delivery_failed(
                        delivery_id,
                        claim.claim_token,
                        "ProviderUnavailable",
                        connection=self.connection,
                        retryable=True
                    )
                )

                delivery = self.get_delivery(
                    delivery_id
                )

                if (
                    attempt_count
                    < MAX_DELIVERY_ATTEMPTS
                ):

                    self.assertIsNotNone(
                        delivery["next_attempt_at"]
                    )

                    self.make_retry_due(
                        delivery_id
                    )

                else:

                    self.assertIsNone(
                        delivery["next_attempt_at"]
                    )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )


# ============================================================
# DELIVERY CANCELLATION TESTS
# ============================================================

class TestNotificationDeliveryCancellation(
    NotificationIntegrationTestBase
):

    def test_cancel_pending_delivery(self):

        delivery_id = self.create_delivery()

        self.assertTrue(
            Notification.cancel_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Cancelled"
        )

        self.assertIsNotNone(
            delivery["cancelled_at"]
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

    def test_cancel_scheduled_retry(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        Notification.mark_delivery_failed(
            delivery_id,
            claim.claim_token,
            "ProviderUnavailable",
            connection=self.connection,
            retryable=True
        )

        self.assertTrue(
            Notification.cancel_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Cancelled"
        )

        self.assertIsNone(
            delivery["next_attempt_at"]
        )

    def test_cancel_processing_with_claim(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertTrue(
            Notification.cancel_delivery(
                delivery_id,
                connection=self.connection,
                claim_token=claim.claim_token
            )
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

    def test_bulk_channel_cancellation(self):

        email_id = self.create_delivery(
            channel="Email"
        )

        sms_id = self.create_delivery(
            channel="SMS"
        )

        cancelled_count = (
            Notification.cancel_user_deliveries(
                self.user_id,
                connection=self.connection,
                channel="Email",
                error_code="PreferenceDisabled"
            )
        )

        self.assertEqual(
            cancelled_count,
            1
        )

        self.assertEqual(
            self.get_delivery(
                email_id
            )["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            self.get_delivery(
                sms_id
            )["delivery_status"],
            "Pending"
        )

    def test_bulk_processing_claim_invalidation(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.assertEqual(
            Notification.cancel_user_deliveries(
                self.user_id,
                connection=self.connection,
                channel="Email",
                error_code="PreferenceDisabled"
            ),
            1
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Cancelled"
        )

        self.assertIsNone(
            delivery["processing_started_at"]
        )

        self.assertFalse(
            Notification.validate_delivery_claim(
                delivery_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

    def test_bulk_cancellation_preserves_history(self):

        sent_id = self.create_delivery()

        sent_claim = self.claim_delivery(
            sent_id
        )

        Notification.mark_delivery_sent(
            sent_id,
            sent_claim.claim_token,
            connection=self.connection
        )

        failed_id = self.create_delivery()

        failed_claim = self.claim_delivery(
            failed_id
        )

        Notification.mark_delivery_failed(
            failed_id,
            failed_claim.claim_token,
            "InvalidRecipient",
            connection=self.connection
        )

        pending_id = self.create_delivery()

        self.assertEqual(
            Notification.cancel_user_deliveries(
                self.user_id,
                connection=self.connection
            ),
            1
        )

        for delivery_id, expected_status in (
            (sent_id, "Sent"),
            (failed_id, "Failed"),
            (pending_id, "Cancelled")
        ):

            self.assertEqual(
                self.get_delivery(
                    delivery_id
                )["delivery_status"],
                expected_status
            )

    def test_bulk_cancellation_user_isolation(self):

        own_id = self.create_delivery()

        other_id = self.create_delivery(
            user_id=self.other_user_id
        )

        Notification.cancel_user_deliveries(
            self.user_id,
            connection=self.connection
        )

        self.assertEqual(
            self.get_delivery(
                own_id
            )["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            self.get_delivery(
                other_id,
                self.other_user_id
            )["delivery_status"],
            "Pending"
        )

    def test_event_only_cancellation(self):

        _, event_id = self.create_event()

        event_notification_id = (
            self.create_notification(
                channels=("Email",),
                notification_type="events",
                event_id=event_id
            )
        )

        event_deliveries = (
            Notification.get_notification_deliveries(
                event_notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        event_delivery_id = (
            event_deliveries[0]["id"]
        )

        system_delivery_id = (
            self.create_delivery()
        )

        self.assertEqual(
            Notification.cancel_user_deliveries(
                self.user_id,
                connection=self.connection,
                event_only=True,
                error_code="EventSubscriptionDisabled"
            ),
            1
        )

        self.assertEqual(
            self.get_delivery(
                event_delivery_id
            )["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            self.get_delivery(
                system_delivery_id
            )["delivery_status"],
            "Pending"
        )

    def test_reenabled_preferences_do_not_revive_claim(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.cursor.execute("""
            UPDATE user_preferences
            SET email_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        Notification.cancel_user_deliveries(
            self.user_id,
            connection=self.connection,
            channel="Email",
            error_code="PreferenceDisabled"
        )

        self.cursor.execute("""
            UPDATE user_preferences
            SET email_notifications = TRUE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        self.assertFalse(
            Notification.validate_delivery_claim(
                delivery_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )


# ============================================================
# ABANDONED DELIVERY RECOVERY TESTS
# ============================================================

class TestNotificationDeliveryRecovery(
    NotificationIntegrationTestBase
):

    def test_current_processing_claim_not_recovered(self):

        delivery_id = self.create_delivery()

        self.claim_delivery(
            delivery_id
        )

        self.assertFalse(
            Notification.recover_abandoned_delivery(
                delivery_id,
                connection=self.connection
            )
        )

    def test_abandoned_delivery_retrieval(self):

        delivery_id = self.create_delivery()

        self.claim_delivery(
            delivery_id
        )

        self.expire_processing_claim(
            delivery_id
        )

        records = (
            Notification.get_abandoned_deliveries(
                limit=500,
                connection=self.connection
            )
        )

        self.assertIn(
            delivery_id,
            {
                record["id"]
                for record in records
            }
        )

    def test_expired_claim_validation_rejected(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.expire_processing_claim(
            delivery_id
        )

        self.assertFalse(
            Notification.validate_delivery_claim(
                delivery_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

    def test_abandoned_delivery_terminal_recovery(self):

        delivery_id = self.create_delivery()

        claim = self.claim_delivery(
            delivery_id
        )

        self.expire_processing_claim(
            delivery_id
        )

        self.assertTrue(
            Notification.recover_abandoned_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Failed"
        )

        self.assertEqual(
            delivery["error_message"],
            "ProcessingTimeout"
        )

        self.assertIsNone(
            delivery["next_attempt_at"]
        )

        self.assertIsNone(
            delivery["processing_started_at"]
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

    def test_abandoned_delivery_retry_recovery(self):

        delivery_id = self.create_delivery()

        first_claim = self.claim_delivery(
            delivery_id
        )

        self.expire_processing_claim(
            delivery_id
        )

        self.assertTrue(
            Notification.recover_abandoned_delivery(
                delivery_id,
                connection=self.connection,
                retryable=True
            )
        )

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertIsNotNone(
            delivery["next_attempt_at"]
        )

        self.make_retry_due(
            delivery_id
        )

        second_claim = self.claim_delivery(
            delivery_id
        )

        self.assertEqual(
            second_claim.attempt_count,
            2
        )

        self.assertNotEqual(
            first_claim.claim_token,
            second_claim.claim_token
        )

    def test_ineligible_abandoned_delivery_cancelled(self):

        delivery_id = self.create_delivery()

        self.claim_delivery(
            delivery_id
        )

        self.expire_processing_claim(
            delivery_id
        )

        self.cursor.execute("""
            UPDATE user_preferences
            SET email_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        self.assertTrue(
            Notification.recover_abandoned_delivery(
                delivery_id,
                connection=self.connection,
                retryable=True
            )
        )

        self.assertEqual(
            self.get_delivery(
                delivery_id
            )["delivery_status"],
            "Cancelled"
        )


# ============================================================
# NOTIFICATION TRANSACTION TESTS
# ============================================================

class TestNotificationTransactions(
    NotificationIntegrationTestBase
):

    def test_notification_creation_rollback(self):

        self.cursor.execute("""
            SAVEPOINT notification_creation
        """)

        notification_id = (
            self.create_notification()
        )

        deliveries = (
            Notification.get_notification_deliveries(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            len(deliveries),
            2
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT notification_creation
        """)

        self.assertIsNone(
            Notification.get_by_id(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            SELECT COUNT(*) AS total
            FROM notification_deliveries
            WHERE notification_id = %s
        """, (
            notification_id,
        ))

        self.assertEqual(
            self.cursor.fetchone()["total"],
            0
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT notification_creation
        """)

    def test_delivery_claim_rollback(self):

        delivery_id = self.create_delivery()

        self.cursor.execute("""
            SAVEPOINT notification_claim
        """)

        claim = self.claim_delivery(
            delivery_id
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT notification_claim
        """)

        delivery = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            delivery["delivery_status"],
            "Pending"
        )

        self.assertEqual(
            delivery["attempt_count"],
            0
        )

        self.assertIsNone(
            delivery["processing_started_at"]
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                delivery_id,
                claim.claim_token,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT notification_claim
        """)

    def test_preference_cancellation_rollback(self):

        delivery_id = self.create_delivery()

        self.cursor.execute("""
            SAVEPOINT notification_cancellation
        """)

        self.cursor.execute("""
            UPDATE user_preferences
            SET email_notifications = FALSE
            WHERE user_id = %s
        """, (
            self.user_id,
        ))

        Notification.cancel_user_deliveries(
            self.user_id,
            connection=self.connection,
            channel="Email",
            error_code="PreferenceDisabled"
        )

        self.assertEqual(
            self.get_delivery(
                delivery_id
            )["delivery_status"],
            "Cancelled"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT notification_cancellation
        """)

        self.assertEqual(
            self.get_delivery(
                delivery_id
            )["delivery_status"],
            "Pending"
        )

        self.assertIn(
            "Email",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT notification_cancellation
        """)

    def test_delivery_status_counts(self):

        pending_id = self.create_delivery()

        processing_id = self.create_delivery()

        self.claim_delivery(
            processing_id
        )

        sent_id = self.create_delivery()

        sent_claim = self.claim_delivery(
            sent_id
        )

        Notification.mark_delivery_sent(
            sent_id,
            sent_claim.claim_token,
            connection=self.connection
        )

        failed_id = self.create_delivery()

        failed_claim = self.claim_delivery(
            failed_id
        )

        Notification.mark_delivery_failed(
            failed_id,
            failed_claim.claim_token,
            "InvalidRecipient",
            connection=self.connection
        )

        cancelled_id = self.create_delivery()

        Notification.cancel_delivery(
            cancelled_id,
            connection=self.connection
        )

        self.assertIsNotNone(
            pending_id
        )

        counts = (
            Notification.get_delivery_status_counts(
                user_id=self.user_id,
                connection=self.connection
            )
        )

        self.assertEqual(
            counts,
            {
                "Pending": 1,
                "Processing": 1,
                "Sent": 1,
                "Failed": 1,
                "Cancelled": 1
            }
        )


# ============================================================
# AUTOMATIC ACCOUNT CANCELLATION TESTS
# ============================================================

class TestAutomaticNotificationCancellation(
    NotificationIntegrationTestBase
):

    # ========================================================
    # AUTOMATIC CANCELLATION HELPERS
    # ========================================================

    def preferences(self, **fields):

        self.assertTrue(
            UserPreferences.update_notification_preferences(
                self.user_id,
                connection=self.connection,
                **fields
            )
        )

    def profile(self):

        record = UserProfile.get_by_user_id(
            self.user_id,
            connection=self.connection
        )

        return UserProfile(
            **{
                key: record[key]
                for key in (
                    "id",
                    "user_id",
                    "first_name",
                    "last_name",
                    "phone",
                    "date_of_birth",
                    "gender",
                    "volunteer_interest"
                )
            }
        )

    def change_email(self):

        self.assertTrue(
            User.update_email(
                self.user_id,
                f"changed_{secrets.token_hex(12)}@example.com",
                connection=self.connection
            )
        )

    def assert_cancelled(self, delivery_id, reason):

        record = self.get_delivery(
            delivery_id
        )

        self.assertEqual(
            record["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            record["error_message"],
            reason
        )

        self.assertIsNotNone(
            record["cancelled_at"]
        )

        self.assertIsNone(
            record["next_attempt_at"]
        )

        self.assertIsNone(
            record["processing_started_at"]
        )

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

    # ========================================================
    # ACCOUNT CANCELLATION TESTS
    # ========================================================

    def test_email_change(self):

        email = self.create_delivery()

        sms = self.create_delivery(
            "SMS"
        )

        other = self.create_delivery(
            user_id=self.other_user_id
        )

        self.change_email()

        self.assert_cancelled(
            email,
            "ContactChanged"
        )

        self.assertEqual(
            self.get_delivery(sms)["delivery_status"],
            "Pending"
        )

        self.assertEqual(
            self.get_delivery(
                other,
                self.other_user_id
            )["delivery_status"],
            "Pending"
        )

        self.assertNotIn(
            "Email",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

    def test_suspend_account(self):

        ids = [
            self.create_delivery(channel)
            for channel in ("Email", "SMS")
        ]

        self.assertTrue(
            User.update_account_status(
                self.user_id,
                "Suspended",
                self.connection
            )
        )

        for delivery_id in ids:

            self.assert_cancelled(
                delivery_id,
                "AccountInactive"
            )

    def test_disable_account(self):

        ids = [
            self.create_delivery(channel)
            for channel in ("Email", "SMS")
        ]

        self.assertTrue(
            User.update_account_status(
                self.user_id,
                "Disabled",
                self.connection
            )
        )

        for delivery_id in ids:

            self.assert_cancelled(
                delivery_id,
                "AccountInactive"
            )

    # ========================================================
    # PHONE CANCELLATION TESTS
    # ========================================================

    def test_phone_change(self):

        sms = self.create_delivery(
            "SMS"
        )

        email = self.create_delivery()

        profile = self.profile()

        profile.phone = "+12025550124"

        self.assertTrue(
            profile.update(connection=self.connection)
        )

        self.assert_cancelled(
            sms,
            "ContactChanged"
        )

        self.assertEqual(
            self.get_delivery(email)["delivery_status"],
            "Pending"
        )

        self.assertFalse(
            UserProfile.is_phone_verified(
                self.user_id,
                connection=self.connection
            )
        )

    def test_phone_removal(self):

        sms = self.create_delivery(
            "SMS"
        )

        profile = self.profile()

        profile.phone = None

        self.assertTrue(
            profile.update(connection=self.connection)
        )

        self.assert_cancelled(
            sms,
            "ContactChanged"
        )

    def test_unchanged_phone(self):

        sms = self.create_delivery(
            "SMS"
        )

        profile = self.profile()

        profile.first_name = "Updated"

        self.assertTrue(
            profile.update(connection=self.connection)
        )

        self.assertEqual(
            self.get_delivery(sms)["delivery_status"],
            "Pending"
        )

        self.assertTrue(
            UserProfile.is_phone_verified(
                self.user_id,
                connection=self.connection
            )
        )

    def test_revoke_phone_verification(self):

        sms = self.create_delivery(
            "SMS"
        )

        self.assertTrue(
            UserProfile.revoke_phone_verification(
                self.user_id,
                self.connection
            )
        )

        self.assert_cancelled(
            sms,
            "RecipientIneligible"
        )

        self.assertEqual(
            self.profile().phone,
            "+12025550123"
        )

    # ========================================================
    # PREFERENCE CANCELLATION TESTS
    # ========================================================

    def test_email_opt_out(self):

        email = self.create_delivery()

        sms = self.create_delivery(
            "SMS"
        )

        self.preferences(
            email_notifications=False
        )

        self.assert_cancelled(
            email,
            "PreferenceDisabled"
        )

        self.assertEqual(
            self.get_delivery(sms)["delivery_status"],
            "Pending"
        )

    def test_sms_opt_out(self):

        sms = self.create_delivery(
            "SMS"
        )

        email = self.create_delivery()

        self.preferences(
            sms_notifications=False
        )

        self.assert_cancelled(
            sms,
            "PreferenceDisabled"
        )

        self.assertEqual(
            self.get_delivery(email)["delivery_status"],
            "Pending"
        )

    def test_event_opt_out(self):

        _, event_id = self.create_event()

        event = self.create_notification(
            notification_type="events",
            event_id=event_id
        )

        ids = [
            r["id"]
            for r in Notification.get_notification_deliveries(
                event,
                self.user_id,
                connection=self.connection
            )
        ]

        self.assertEqual(
            len(ids),
            2
        )

        system = self.create_delivery()

        self.preferences(
            event_notifications=False
        )

        for delivery_id in ids:

            self.assert_cancelled(
                delivery_id,
                "EventSubscriptionDisabled"
            )

        self.assertEqual(
            self.get_delivery(system)["delivery_status"],
            "Pending"
        )

    def test_in_app_opt_out(self):

        visible = self.create_notification()

        email = self.create_delivery()

        self.preferences(
            in_app_notifications=False
        )

        self.assertIsNotNone(
            Notification.get_by_id(
                visible,
                self.user_id,
                connection=self.connection
            )
        )

        self.assertIsNone(
            self.create_notification(channels=("InApp",))
        )

        self.assertEqual(
            self.get_delivery(email)["delivery_status"],
            "Pending"
        )

    # ========================================================
    # DELIVERY HISTORY AND REACTIVATION TESTS
    # ========================================================

    def test_opt_out_preserves_history_and_cancels_retry(self):

        (sent, failed, retry, processing) = [self.create_delivery() for _ in range(4)]

        self.assertTrue(
            Notification.mark_delivery_sent(
                sent,
                self.claim_delivery(sent).claim_token,
                connection=self.connection
            )
        )

        self.assertTrue(
            Notification.mark_delivery_failed(
                failed,
                self.claim_delivery(failed).claim_token,
                "InvalidRecipient",
                connection=self.connection
            )
        )

        self.assertTrue(
            Notification.mark_delivery_failed(
                retry,
                self.claim_delivery(retry).claim_token,
                "ProviderUnavailable",
                connection=self.connection,
                retryable=True
            )
        )

        claim = self.claim_delivery(
            processing
        )

        self.preferences(
            email_notifications=False
        )

        self.assertEqual(
            self.get_delivery(sent)["delivery_status"],
            "Sent"
        )

        self.assertEqual(
            self.get_delivery(failed)["delivery_status"],
            "Failed"
        )

        self.assert_cancelled(
            retry,
            "PreferenceDisabled"
        )

        self.assert_cancelled(
            processing,
            "PreferenceDisabled"
        )

        self.preferences(
            email_notifications=True
        )

        self.assert_cancelled(
            processing,
            "PreferenceDisabled"
        )

        self.assertFalse(
            Notification.mark_delivery_sent(
                processing,
                claim.claim_token,
                connection=self.connection
            )
        )

        self.assertIsNotNone(
            self.create_delivery()
        )

    # ========================================================
    # TRANSACTION ROLLBACK TESTS
    # ========================================================

    def test_email_change_rollback(self):

        delivery = self.create_delivery()

        before = User.get_by_id(
            self.user_id,
            connection=self.connection
        )

        self.cursor.execute("""
            SAVEPOINT automatic_cancel
        """)

        self.change_email()

        self.assert_cancelled(
            delivery,
            "ContactChanged"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT automatic_cancel
        """)

        self.assertEqual(
            self.get_delivery(delivery)["delivery_status"],
            "Pending"
        )

        self.assertEqual(
            User.get_by_id(
                self.user_id,
                connection=self.connection
            ),
            before
        )

        self.assertIn(
            "Email",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT automatic_cancel
        """)

    def test_phone_change_rollback(self):

        delivery = self.create_delivery(
            "SMS"
        )

        self.cursor.execute("""
            SAVEPOINT automatic_cancel
        """)

        profile = self.profile()

        profile.phone = None

        self.assertTrue(
            profile.update(connection=self.connection)
        )

        self.assert_cancelled(
            delivery,
            "ContactChanged"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT automatic_cancel
        """)

        self.assertEqual(
            self.get_delivery(delivery)["delivery_status"],
            "Pending"
        )

        self.assertEqual(
            self.profile().phone,
            "+12025550123"
        )

        self.assertIn(
            "SMS",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT automatic_cancel
        """)

    def test_preference_opt_out_rollback(self):

        delivery = self.create_delivery()

        self.cursor.execute("""
            SAVEPOINT automatic_cancel
        """)

        self.preferences(
            email_notifications=False
        )

        self.assert_cancelled(
            delivery,
            "PreferenceDisabled"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT automatic_cancel
        """)

        self.assertEqual(
            self.get_delivery(delivery)["delivery_status"],
            "Pending"
        )

        self.assertIn(
            "Email",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT automatic_cancel
        """)

    def test_account_status_rollback(self):

        delivery = self.create_delivery()

        self.cursor.execute("""
            SAVEPOINT automatic_cancel
        """)

        self.assertTrue(
            User.update_account_status(
                self.user_id,
                "Suspended",
                self.connection
            )
        )

        self.assert_cancelled(
            delivery,
            "AccountInactive"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT automatic_cancel
        """)

        self.assertEqual(
            self.get_delivery(delivery)["delivery_status"],
            "Pending"
        )

        self.assertIn(
            "Email",
            Notification.get_eligible_channels(
                self.user_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT automatic_cancel
        """)


# ============================================================
# EVENT PREFERENCE INTEGRATION TESTS
# ============================================================

class TestEventPreferences(
    NotificationIntegrationTestBase
):

    def set_consent(self, event_type_id, enabled):

        self.assertTrue(
            UserEventPreferences.set_notification_preference(
                self.user_id,
                event_type_id,
                enabled,
                connection=self.connection
            )
        )

    def event_notification(self, event_id):

        return self.create_notification(
            notification_type="Events",
            event_id=event_id
        )

    def event_delivery(self, event_id):

        notification_id = self.event_notification(
            event_id
        )

        self.assertIsNotNone(
            notification_id
        )

        deliveries = Notification.get_notification_deliveries(
            notification_id,
            self.user_id,
            connection=self.connection
        )

        return notification_id, deliveries[0]["id"]

    def test_interest_requires_explicit_consent(self):

        event_type_id, event_id = self.create_event(
            opt_in=False
        )

        self.assertIsNone(
            self.event_notification(event_id)
        )

        UserEventPreferences.add_interest(
            self.user_id,
            event_type_id,
            connection=self.connection
        )

        self.assertIsNone(
            self.event_notification(event_id)
        )

        self.set_consent(event_type_id, True)

        self.assertTrue(
            UserEventPreferences.is_notification_enabled(
                self.user_id,
                event_type_id,
                connection=self.connection
            )
        )

        self.assertIsNotNone(
            self.event_notification(event_id)
        )

    def test_missing_event_association_denied(self):

        self.assertIsNone(
            self.create_notification(
                notification_type="Events"
            )
        )

    def test_category_opt_out_preserves_history_and_isolation(self):

        event_type_id, event_id = self.create_event()

        _, other_event_id = self.create_event()

        notification_id, delivery_id = self.event_delivery(
            event_id
        )

        _, other_delivery_id = self.event_delivery(
            other_event_id
        )

        self.set_consent(event_type_id, False)

        self.assertIsNone(
            self.event_notification(event_id)
        )

        self.assertEqual(
            self.get_delivery(delivery_id)["delivery_status"],
            "Cancelled"
        )

        self.assertEqual(
            self.get_delivery(other_delivery_id)["delivery_status"],
            "Pending"
        )

        self.assertIsNotNone(
            Notification.get_by_id(
                notification_id,
                self.user_id,
                connection=self.connection
            )
        )

        self.set_consent(event_type_id, True)

        self.assertIsNone(
            Notification.claim_delivery(
                delivery_id,
                connection=self.connection
            )
        )

        self.assertIsNotNone(
            self.event_notification(event_id)
        )

    def test_remove_interest_cancels_delivery(self):

        event_type_id, event_id = self.create_event()

        _, delivery_id = self.event_delivery(event_id)

        UserEventPreferences.remove_interest(
            self.user_id,
            event_type_id,
            connection=self.connection
        )

        self.assertIsNone(
            self.event_notification(event_id)
        )

        self.assertEqual(
            self.get_delivery(delivery_id)["delivery_status"],
            "Cancelled"
        )

    def test_category_opt_out_rollback(self):

        event_type_id, event_id = self.create_event()

        _, delivery_id = self.event_delivery(event_id)

        self.cursor.execute("""
            SAVEPOINT event_consent
        """)

        self.set_consent(event_type_id, False)

        self.assertEqual(
            self.get_delivery(delivery_id)["delivery_status"],
            "Cancelled"
        )

        self.cursor.execute("""
            ROLLBACK TO SAVEPOINT event_consent
        """)

        self.assertEqual(
            self.get_delivery(delivery_id)["delivery_status"],
            "Pending"
        )

        self.assertTrue(
            UserEventPreferences.is_notification_enabled(
                self.user_id,
                event_type_id,
                connection=self.connection
            )
        )

        self.cursor.execute("""
            RELEASE SAVEPOINT event_consent
        """)

    def test_delivery_revalidates_category_consent(self):

        event_type_id, event_id = self.create_event()

        _, pending_id = self.event_delivery(event_id)

        _, processing_id = self.event_delivery(event_id)

        claim = self.claim_delivery(processing_id)

        self.cursor.execute("""
            UPDATE user_event_preferences
            SET notify_enabled = FALSE
            WHERE user_id = %s AND event_type_id = %s
        """, (
            self.user_id,
            event_type_id
        ))

        self.assertIsNone(
            Notification.claim_delivery(
                pending_id,
                connection=self.connection
            )
        )

        self.assertFalse(
            Notification.validate_delivery_claim(
                processing_id,
                claim.claim_token,
                claim.recipient,
                connection=self.connection
            )
        )

        for delivery_id in (pending_id, processing_id):

            self.assertEqual(
                self.get_delivery(delivery_id)["delivery_status"],
                "Cancelled"
            )


# ============================================================
# TEST EXECUTION
# ============================================================

if __name__ == "__main__":

    unittest.main(verbosity=2)