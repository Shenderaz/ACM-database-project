import unittest
import hashlib

from uuid import uuid4

from werkzeug.security import generate_password_hash

from Database.database import (
    get_connection,
    get_database_config,
    is_test_mode
)

from Model.user_model import User
from Model.role_model import Role
from Model.token_model import Token, TOKEN_TYPES
from Model.account_application_model import AccountApplication


# ============================================================
# TEST DATABASE SAFETY CONFIGURATION
# ============================================================

EXPECTED_TEST_DATABASE = "acm_test_database"

EXPECTED_TEST_USER = "acm_test_user"

EXPECTED_MYSQL_ACCOUNT = "acm_test_user@localhost"

TEST_PASSWORD = "Synthetic-Integration-Password-123!"

UPDATED_TEST_PASSWORD = "Synthetic-Updated-Password-456!"


# ============================================================
# TOKEN INTEGRATION TESTS
# ============================================================

class TestTokenIntegration(unittest.TestCase):

    # ========================================================
    # DATABASE SAFETY
    # ========================================================

    @staticmethod
    def validate_test_connection(connection):

        if not is_test_mode():

            raise RuntimeError(
                "Integration tests require ACM_TEST_MODE=1."
            )

        config = get_database_config()

        if (
            config["database"] != EXPECTED_TEST_DATABASE
            or config["user"] != EXPECTED_TEST_USER
        ):

            raise RuntimeError(
                "Unsafe integration test configuration."
            )

        cursor = connection.cursor(buffered=True)

        try:

            cursor.execute("""
                SELECT DATABASE(), CURRENT_USER()
            """)

            database_name, mysql_account = cursor.fetchone()

            if database_name != EXPECTED_TEST_DATABASE:

                raise RuntimeError(
                    "Integration tests cannot access "
                    "the selected database."
                )

            if mysql_account != EXPECTED_MYSQL_ACCOUNT:

                raise RuntimeError(
                    "Integration tests require the "
                    "restricted MySQL account."
                )

            cursor.execute("SHOW GRANTS")

            grants = {
                row[0] for row in cursor.fetchall()
            }

            usage_grant = (
                "GRANT USAGE ON *.* TO "
                "`acm_test_user`@`localhost`"
            )

            schema_grants = {
                (
                    "GRANT ALL PRIVILEGES ON "
                    "`acm\\_test\\_database`.* TO "
                    "`acm_test_user`@`localhost`"
                ),
                (
                    "GRANT ALL PRIVILEGES ON "
                    "`acm_test_database`.* TO "
                    "`acm_test_user`@`localhost`"
                )
            }

            if not any(
                grants == {usage_grant, schema_grant}
                for schema_grant in schema_grants
            ):

                raise RuntimeError(
                    "Unexpected test database privileges."
                )

            cursor.execute("SELECT CURRENT_ROLE()")

            if cursor.fetchone()[0] != "NONE":

                raise RuntimeError(
                    "Unexpected active MySQL roles."
                )

        finally:

            cursor.close()

    # ========================================================
    # CLASS SETUP
    # ========================================================

    @classmethod
    def setUpClass(cls):

        if not is_test_mode():

            raise unittest.SkipTest(
                "Token integration tests require "
                "ACM_TEST_MODE=1."
            )

        config = get_database_config()

        if (
            config["database"] != EXPECTED_TEST_DATABASE
            or config["user"] != EXPECTED_TEST_USER
        ):

            raise RuntimeError(
                "Unsafe integration test configuration."
            )

        connection = get_connection()

        try:

            cls.validate_test_connection(connection)

        finally:

            connection.close()

        cls.password_hash = generate_password_hash(
            TEST_PASSWORD,
            method="scrypt:32768:8:1"
        )

        cls.updated_password_hash = generate_password_hash(
            UPDATED_TEST_PASSWORD,
            method="scrypt:32768:8:1"
        )

    # ========================================================
    # TEST SETUP AND CLEANUP
    # ========================================================

    def setUp(self):

        self.connection = get_connection()

        self.addCleanup(
            self.cleanup_connection
        )

        self.validate_test_connection(
            self.connection
        )

        self.connection.rollback()

        self.connection.start_transaction()

    def cleanup_connection(self):

        try:

            self.connection.rollback()

        finally:

            self.connection.close()

    # ========================================================
    # SYNTHETIC ACCOUNT HELPERS
    # ========================================================

    def create_user(self, active=True):

        identifier = uuid4().hex

        user = User(
            username=f"test_{identifier}",
            email=f"test_{identifier}@example.invalid",
            password_hash=self.password_hash
        )

        user.save(
            connection=self.connection
        )

        if active:

            activated = User.activate_self_registered_user(
                user_id=user.id,
                role_name="Attendee",
                connection=self.connection
            )

            self.assertTrue(activated)

        return user

    def create_admin(self):

        Role.lock_admin_guard(
            self.connection
        )

        user = self.create_user(
            active=False
        )

        cursor = self.connection.cursor(
            buffered=True
        )

        try:

            cursor.execute("""
                SELECT id
                FROM roles
                WHERE name = 'Admin'
            """)

            role = cursor.fetchone()

            self.assertIsNotNone(role)

            cursor.execute("""
                UPDATE users
                SET account_status = 'Active',
                    approved_at = UTC_TIMESTAMP(),
                    email_verified_at = UTC_TIMESTAMP()
                WHERE id = %s
            """, (
                user.id,
            ))

            self.assertEqual(
                cursor.rowcount,
                1
            )

            cursor.execute("""
                INSERT INTO user_roles (
                    user_id,
                    role_id,
                    assigned_by
                )
                VALUES (%s, %s, NULL)
            """, (
                user.id,
                role[0]
            ))

        finally:

            cursor.close()

        return user

    # ========================================================
    # TOKEN ASSERTION HELPERS
    # ========================================================

    def get_token_metadata(self, issued_token):

        metadata = Token.get_by_id(
            token_id=issued_token.id,
            token_type=issued_token.token_type,
            connection=self.connection
        )

        self.assertIsNotNone(metadata)

        return metadata

    def assert_token_status(
        self,
        issued_token,
        expected_status
    ):

        metadata = self.get_token_metadata(
            issued_token
        )

        self.assertEqual(
            metadata["token_status"],
            expected_status
        )

        if expected_status == "Used":

            self.assertIsNotNone(
                metadata["used_at"]
            )

            self.assertIsNone(
                metadata["invalidated_at"]
            )

        elif expected_status == "Invalidated":

            self.assertIsNone(
                metadata["used_at"]
            )

            self.assertIsNotNone(
                metadata["invalidated_at"]
            )

        else:

            self.assertIsNone(
                metadata["used_at"]
            )

            self.assertIsNone(
                metadata["invalidated_at"]
            )

        return metadata

    def assert_token_valid(self, issued_token):

        self.assertTrue(
            Token.is_valid(
                raw_token=issued_token.raw_token,
                token_type=issued_token.token_type,
                connection=self.connection
            )
        )

        self.assert_token_status(
            issued_token,
            "Valid"
        )

    def assert_token_unusable(self, issued_token):

        self.assertFalse(
            Token.is_valid(
                raw_token=issued_token.raw_token,
                token_type=issued_token.token_type,
                connection=self.connection
            )
        )

        self.assertIsNone(
            Token.consume(
                raw_token=issued_token.raw_token,
                token_type=issued_token.token_type,
                connection=self.connection
            )
        )

    def issue_both_tokens(self, user_id):

        password_token = Token.issue_password_reset(
            user_id=user_id,
            connection=self.connection
        )

        email_token = Token.issue_email_verification(
            user_id=user_id,
            connection=self.connection
        )

        return password_token, email_token

    # ========================================================
    # TOKEN ISSUANCE TESTS
    # ========================================================

    def test_password_reset_issuance(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assertEqual(
            issued.user_id,
            user.id
        )

        self.assertEqual(
            issued.token_type,
            "PasswordReset"
        )

        self.assertEqual(
            issued.email,
            user.email
        )

        self.assert_token_valid(issued)

    def test_email_verification_issuance(self):

        user = self.create_user(
            active=False
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        self.assertEqual(
            issued.user_id,
            user.id
        )

        self.assertEqual(
            issued.token_type,
            "EmailVerification"
        )

        self.assert_token_valid(issued)

    def test_token_hash_storage(self):

        user = self.create_user()

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                issued = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                table_name = Token._get_table_name(
                    token_type
                )

                cursor = self.connection.cursor(
                    buffered=True
                )

                try:

                    cursor.execute(f"""
                        SELECT token_hash
                        FROM `{table_name}`
                        WHERE id = %s
                    """, (
                        issued.id,
                    ))

                    stored_hash = cursor.fetchone()[0]

                finally:

                    cursor.close()

                expected_hash = hashlib.sha256(
                    issued.raw_token.encode("utf-8")
                ).hexdigest()

                self.assertEqual(
                    stored_hash,
                    expected_hash
                )

                self.assertNotEqual(
                    stored_hash,
                    issued.raw_token
                )

                metadata = self.get_token_metadata(
                    issued
                )

                self.assertNotIn(
                    "token_hash",
                    metadata
                )

                self.assertNotIn(
                    "raw_token",
                    metadata
                )

    def test_token_expiration_duration(self):

        user = self.create_user()

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                issued = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                metadata = self.get_token_metadata(
                    issued
                )

                duration = (
                    metadata["expires_at"]
                    - metadata["created_at"]
                )

                self.assertEqual(
                    duration.total_seconds(),
                    Token.get_expiration_minutes(
                        token_type
                    ) * 60
                )

    # ========================================================
    # TOKEN REPLACEMENT TESTS
    # ========================================================

    def test_replacement_invalidates_previous_token(self):

        user = self.create_user()

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                first = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                second = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                self.assertNotEqual(
                    first.id,
                    second.id
                )

                self.assert_token_status(
                    first,
                    "Invalidated"
                )

                self.assert_token_unusable(first)

                self.assert_token_valid(second)

                self.assertEqual(
                    Token.count_user_tokens(
                        user.id,
                        token_type,
                        valid_only=True,
                        connection=self.connection
                    ),
                    1
                )

    def test_replacement_preserves_other_token_type(self):

        user = self.create_user()

        password_token, email_token = (
            self.issue_both_tokens(user.id)
        )

        replacement = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assert_token_status(
            password_token,
            "Invalidated"
        )

        self.assert_token_valid(replacement)

        self.assert_token_valid(email_token)

    # ========================================================
    # TOKEN CONSUMPTION TESTS
    # ========================================================

    def test_password_reset_consumption(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        consumed = Token.consume_password_reset(
            issued.raw_token,
            self.connection
        )

        self.assertIsNotNone(consumed)

        self.assertEqual(
            consumed["user_id"],
            user.id
        )

        self.assertTrue(
            User.update_password_hash(
                user.id,
                self.updated_password_hash,
                connection=self.connection
            )
        )

        self.assert_token_status(
            issued,
            "Used"
        )

        self.assertEqual(
            User.get_password_hash(
                user.id,
                connection=self.connection
            ),
            self.updated_password_hash
        )

    def test_email_verification_consumption(self):

        user = self.create_user(
            active=False
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        consumed = Token.consume_email_verification(
            issued.raw_token,
            self.connection
        )

        self.assertIsNotNone(consumed)

        self.assertTrue(
            User.verify_email(
                user_id=user.id,
                expected_email=consumed["email"],
                connection=self.connection
            )
        )

        self.assert_token_status(
            issued,
            "Used"
        )

        account = User.get_by_id(
            user.id,
            connection=self.connection
        )

        self.assertIsNotNone(
            account["email_verified_at"]
        )

        self.assertEqual(
            account["account_status"],
            "Pending"
        )

    def test_token_cannot_be_consumed_twice(self):

        user = self.create_user()

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                issued = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                consumed = Token.consume(
                    issued.raw_token,
                    token_type,
                    self.connection
                )

                self.assertIsNotNone(consumed)

                self.assert_token_unusable(issued)

                self.assert_token_status(
                    issued,
                    "Used"
                )

    def test_expired_token_cannot_be_consumed(self):

        user = self.create_user()

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                issued = Token.issue(
                    user.id,
                    token_type,
                    self.connection
                )

                table_name = Token._get_table_name(
                    token_type
                )

                cursor = self.connection.cursor()

                try:

                    cursor.execute(f"""
                        UPDATE `{table_name}`
                        SET created_at = TIMESTAMPADD(
                                MINUTE,
                                -60,
                                UTC_TIMESTAMP()
                            ),
                            expires_at = TIMESTAMPADD(
                                MINUTE,
                                -1,
                                UTC_TIMESTAMP()
                            )
                        WHERE id = %s
                    """, (
                        issued.id,
                    ))

                finally:

                    cursor.close()

                self.assert_token_status(
                    issued,
                    "Expired"
                )

                self.assert_token_unusable(issued)

    # ========================================================
    # TOKEN INVALIDATION TESTS
    # ========================================================

    def test_manual_token_invalidation(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assertTrue(
            Token.invalidate_token(
                issued.id,
                issued.token_type,
                self.connection
            )
        )

        self.assert_token_status(
            issued,
            "Invalidated"
        )

        self.assert_token_unusable(issued)

        self.assertFalse(
            Token.invalidate_token(
                issued.id,
                issued.token_type,
                self.connection
            )
        )

    def test_invalidate_one_token_type(self):

        user = self.create_user()

        password_token, email_token = (
            self.issue_both_tokens(user.id)
        )

        count = Token.invalidate_user_tokens(
            user.id,
            "PasswordReset",
            self.connection
        )

        self.assertEqual(count, 1)

        self.assert_token_status(
            password_token,
            "Invalidated"
        )

        self.assert_token_valid(email_token)

    def test_invalidate_all_token_types(self):

        user = self.create_user()

        password_token, email_token = (
            self.issue_both_tokens(user.id)
        )

        counts = Token.invalidate_all_user_tokens(
            user.id,
            self.connection
        )

        self.assertEqual(
            counts,
            {
                "PasswordReset": 1,
                "EmailVerification": 1
            }
        )

        for issued in (password_token, email_token):

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            self.assert_token_unusable(issued)

    # ========================================================
    # EMAIL CHANGE TESTS
    # ========================================================

    def test_email_change_invalidates_both_token_types(self):

        user = self.create_user()

        tokens = self.issue_both_tokens(
            user.id
        )

        previous_version = User.get_session_version(
            user.id,
            connection=self.connection
        )

        new_email = (
            f"updated_{uuid4().hex}@example.invalid"
        )

        self.assertTrue(
            User.update_email(
                user.id,
                new_email,
                connection=self.connection
            )
        )

        for issued in tokens:

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            self.assert_token_unusable(issued)

        account = User.get_by_id(
            user.id,
            connection=self.connection
        )

        self.assertEqual(
            account["email"],
            new_email
        )

        self.assertIsNone(
            account["email_verified_at"]
        )

        self.assertEqual(
            account["session_version"],
            previous_version + 1
        )

    def test_unchanged_email_preserves_tokens(self):

        user = self.create_user()

        tokens = self.issue_both_tokens(
            user.id
        )

        previous_version = User.get_session_version(
            user.id,
            connection=self.connection
        )

        self.assertFalse(
            User.update_email(
                user.id,
                user.email,
                connection=self.connection
            )
        )

        for issued in tokens:

            self.assert_token_valid(issued)

        self.assertEqual(
            User.get_session_version(
                user.id,
                connection=self.connection
            ),
            previous_version
        )

    # ========================================================
    # PASSWORD CHANGE TESTS
    # ========================================================

    def test_password_change_invalidates_reset_only(self):

        user = self.create_user()

        password_token, email_token = (
            self.issue_both_tokens(user.id)
        )

        previous_version = User.get_session_version(
            user.id,
            connection=self.connection
        )

        self.assertTrue(
            User.update_password_hash(
                user.id,
                self.updated_password_hash,
                connection=self.connection
            )
        )

        self.assert_token_status(
            password_token,
            "Invalidated"
        )

        self.assert_token_unusable(password_token)

        self.assert_token_valid(email_token)

        self.assertEqual(
            User.get_session_version(
                user.id,
                connection=self.connection
            ),
            previous_version + 1
        )

    def test_account_change_preserves_used_token(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assertIsNotNone(
            Token.consume_password_reset(
                issued.raw_token,
                self.connection
            )
        )

        before = self.assert_token_status(
            issued,
            "Used"
        )

        User.update_password_hash(
            user.id,
            self.updated_password_hash,
            connection=self.connection
        )

        after = self.assert_token_status(
            issued,
            "Used"
        )

        self.assertEqual(
            before["used_at"],
            after["used_at"]
        )

    # ========================================================
    # ACCOUNT STATUS TESTS
    # ========================================================

    def test_suspension_invalidates_both_token_types(self):

        Role.lock_admin_guard(self.connection)

        user = self.create_user()

        tokens = self.issue_both_tokens(
            user.id
        )

        self.assertTrue(
            User.update_account_status(
                user.id,
                "Suspended",
                self.connection
            )
        )

        for issued in tokens:

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            self.assert_token_unusable(issued)

    def test_disabling_invalidates_both_token_types(self):

        Role.lock_admin_guard(self.connection)

        user = self.create_user()

        tokens = self.issue_both_tokens(
            user.id
        )

        self.assertTrue(
            User.update_account_status(
                user.id,
                "Disabled",
                self.connection
            )
        )

        for issued in tokens:

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            self.assert_token_unusable(issued)

    def test_restoration_does_not_reactivate_tokens(self):

        Role.lock_admin_guard(self.connection)

        user = self.create_user()

        tokens = self.issue_both_tokens(
            user.id
        )

        self.assertTrue(
            User.update_account_status(
                user.id,
                "Suspended",
                self.connection
            )
        )

        self.assertTrue(
            User.restore(
                user.id,
                self.connection
            )
        )

        account = User.get_by_id(
            user.id,
            connection=self.connection
        )

        self.assertEqual(
            account["account_status"],
            "Active"
        )

        for issued in tokens:

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            self.assert_token_unusable(issued)

        replacement = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assert_token_valid(replacement)

    # ========================================================
    # ACCOUNT ELIGIBILITY TESTS
    # ========================================================

    def test_pending_account_cannot_receive_reset_token(self):

        user = self.create_user(
            active=False
        )

        with self.assertRaises(ValueError):

            Token.issue_password_reset(
                user.id,
                self.connection
            )

    def test_inactive_account_cannot_receive_tokens(self):

        Role.lock_admin_guard(self.connection)

        user = self.create_user()

        User.update_account_status(
            user.id,
            "Suspended",
            self.connection
        )

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                with self.assertRaises(ValueError):

                    Token.issue(
                        user.id,
                        token_type,
                        self.connection
                    )

    def test_verified_email_cannot_receive_verification_token(self):

        user = self.create_user()

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        consumed = Token.consume_email_verification(
            issued.raw_token,
            self.connection
        )

        self.assertIsNotNone(consumed)

        self.assertTrue(
            User.verify_email(
                user.id,
                consumed["email"],
                self.connection
            )
        )

        with self.assertRaises(ValueError):

            Token.issue_email_verification(
                user.id,
                self.connection
            )

    # ========================================================
    # APPLICATION REJECTION TESTS
    # ========================================================

    def test_pending_application_rejection_invalidates_token(self):

        admin = self.create_admin()

        user = self.create_user(
            active=False
        )

        application = AccountApplication.submit(
            user_id=user.id,
            application_notes="Synthetic application",
            connection=self.connection
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        result = AccountApplication.reject(
            application_id=application.id,
            reviewed_by=admin.id,
            review_notes="Synthetic rejection",
            connection=self.connection
        )

        self.assertTrue(
            result["account_rejected"]
        )

        self.assertEqual(
            result["account_status"],
            "Rejected"
        )

        self.assert_token_status(
            issued,
            "Invalidated"
        )

        self.assert_token_unusable(issued)

        account = User.get_by_id(
            user.id,
            connection=self.connection
        )

        self.assertEqual(
            account["account_status"],
            "Rejected"
        )

    def test_active_application_rejection_preserves_reset_token(self):

        admin = self.create_admin()

        user = self.create_user()

        verification = Token.issue_email_verification(
            user.id,
            self.connection
        )

        consumed = Token.consume_email_verification(
            verification.raw_token,
            self.connection
        )

        self.assertIsNotNone(consumed)

        self.assertTrue(
            User.verify_email(
                user.id,
                consumed["email"],
                self.connection
            )
        )

        application = AccountApplication.submit(
            user_id=user.id,
            connection=self.connection
        )

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        result = AccountApplication.reject(
            application_id=application.id,
            reviewed_by=admin.id,
            review_notes="Synthetic rejection",
            connection=self.connection
        )

        self.assertFalse(
            result["account_rejected"]
        )

        self.assertEqual(
            result["account_status"],
            "Active"
        )

        self.assert_token_valid(issued)

        self.assert_token_status(
            verification,
            "Used"
        )

    def test_unauthorized_reviewer_cannot_reject(self):

        Role.lock_admin_guard(self.connection)

        reviewer = self.create_user()

        user = self.create_user(
            active=False
        )

        application = AccountApplication.submit(
            user_id=user.id,
            connection=self.connection
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        with self.assertRaises(PermissionError):

            AccountApplication.reject(
                application_id=application.id,
                reviewed_by=reviewer.id,
                review_notes="Unauthorized rejection",
                connection=self.connection
            )

        self.assert_token_valid(issued)

        record = AccountApplication.get_by_id(
            application.id,
            connection=self.connection
        )

        self.assertEqual(
            record["application_status"],
            "Pending"
        )

    def test_rejection_requires_notes(self):

        admin = self.create_admin()

        user = self.create_user(
            active=False
        )

        application = AccountApplication.submit(
            user_id=user.id,
            connection=self.connection
        )

        with self.assertRaises(ValueError):

            AccountApplication.reject(
                application_id=application.id,
                reviewed_by=admin.id,
                review_notes="",
                connection=self.connection
            )

    def test_application_cannot_be_rejected_twice(self):

        admin = self.create_admin()

        user = self.create_user(
            active=False
        )

        application = AccountApplication.submit(
            user_id=user.id,
            connection=self.connection
        )

        AccountApplication.reject(
            application_id=application.id,
            reviewed_by=admin.id,
            review_notes="First rejection",
            connection=self.connection
        )

        with self.assertRaises(ValueError):

            AccountApplication.reject(
                application_id=application.id,
                reviewed_by=admin.id,
                review_notes="Second rejection",
                connection=self.connection
            )

    # ========================================================
    # TRANSACTION ROLLBACK TESTS
    # ========================================================

    def test_token_issuance_rollback(self):

        user = self.create_user()

        cursor = self.connection.cursor()

        try:

            cursor.execute(
                "SAVEPOINT before_token_issuance"
            )

            issued = Token.issue_password_reset(
                user.id,
                self.connection
            )

            self.assert_token_valid(issued)

            cursor.execute(
                "ROLLBACK TO SAVEPOINT before_token_issuance"
            )

            self.assertIsNone(
                Token.get_by_id(
                    issued.id,
                    issued.token_type,
                    connection=self.connection
                )
            )

        finally:

            cursor.close()

    def test_replacement_rollback_restores_previous_token(self):

        user = self.create_user()

        original = Token.issue_password_reset(
            user.id,
            self.connection
        )

        cursor = self.connection.cursor()

        try:

            cursor.execute(
                "SAVEPOINT before_replacement"
            )

            replacement = Token.issue_password_reset(
                user.id,
                self.connection
            )

            self.assert_token_status(
                original,
                "Invalidated"
            )

            cursor.execute(
                "ROLLBACK TO SAVEPOINT before_replacement"
            )

            self.assert_token_valid(original)

            self.assertIsNone(
                Token.get_by_id(
                    replacement.id,
                    replacement.token_type,
                    connection=self.connection
                )
            )

        finally:

            cursor.close()

    def test_password_reset_transaction_rollback(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        previous_version = User.get_session_version(
            user.id,
            connection=self.connection
        )

        cursor = self.connection.cursor()

        try:

            cursor.execute(
                "SAVEPOINT before_password_reset"
            )

            self.assertIsNotNone(
                Token.consume_password_reset(
                    issued.raw_token,
                    self.connection
                )
            )

            self.assertTrue(
                User.update_password_hash(
                    user.id,
                    self.updated_password_hash,
                    connection=self.connection
                )
            )

            self.assert_token_status(
                issued,
                "Used"
            )

            cursor.execute(
                "ROLLBACK TO SAVEPOINT before_password_reset"
            )

            self.assert_token_valid(issued)

            self.assertEqual(
                User.get_password_hash(
                    user.id,
                    connection=self.connection
                ),
                self.password_hash
            )

            self.assertEqual(
                User.get_session_version(
                    user.id,
                    connection=self.connection
                ),
                previous_version
            )

        finally:

            cursor.close()

    def test_email_verification_transaction_rollback(self):

        user = self.create_user(
            active=False
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        cursor = self.connection.cursor()

        try:

            cursor.execute(
                "SAVEPOINT before_email_verification"
            )

            consumed = Token.consume_email_verification(
                issued.raw_token,
                self.connection
            )

            self.assertIsNotNone(consumed)

            self.assertTrue(
                User.verify_email(
                    user.id,
                    consumed["email"],
                    self.connection
                )
            )

            self.assert_token_status(
                issued,
                "Used"
            )

            cursor.execute(
                "ROLLBACK TO SAVEPOINT "
                "before_email_verification"
            )

            self.assert_token_valid(issued)

            account = User.get_by_id(
                user.id,
                connection=self.connection
            )

            self.assertIsNone(
                account["email_verified_at"]
            )

        finally:

            cursor.close()

    def test_application_rejection_transaction_rollback(self):

        admin = self.create_admin()

        user = self.create_user(
            active=False
        )

        application = AccountApplication.submit(
            user_id=user.id,
            connection=self.connection
        )

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        cursor = self.connection.cursor()

        try:

            cursor.execute(
                "SAVEPOINT before_application_rejection"
            )

            AccountApplication.reject(
                application_id=application.id,
                reviewed_by=admin.id,
                review_notes="Synthetic rejection",
                connection=self.connection
            )

            self.assert_token_status(
                issued,
                "Invalidated"
            )

            cursor.execute(
                "ROLLBACK TO SAVEPOINT "
                "before_application_rejection"
            )

            self.assert_token_valid(issued)

            account = User.get_by_id(
                user.id,
                connection=self.connection
            )

            record = AccountApplication.get_by_id(
                application.id,
                connection=self.connection
            )

            self.assertEqual(
                account["account_status"],
                "Pending"
            )

            self.assertEqual(
                record["application_status"],
                "Pending"
            )

        finally:

            cursor.close()

    # ========================================================
    # TOKEN METADATA TESTS
    # ========================================================

    def test_token_history_and_latest_token(self):

        user = self.create_user()

        first = Token.issue_password_reset(
            user.id,
            self.connection
        )

        second = Token.issue_password_reset(
            user.id,
            self.connection
        )

        history = Token.get_user_tokens(
            user.id,
            "PasswordReset",
            connection=self.connection
        )

        self.assertEqual(
            len(history),
            2
        )

        self.assertEqual(
            history[0]["id"],
            second.id
        )

        self.assertEqual(
            history[1]["id"],
            first.id
        )

        latest = Token.get_latest_token(
            user.id,
            "PasswordReset",
            connection=self.connection
        )

        self.assertEqual(
            latest["id"],
            second.id
        )

    def test_has_valid_token_after_invalidation(self):

        user = self.create_user()

        issued = Token.issue_password_reset(
            user.id,
            self.connection
        )

        self.assertTrue(
            Token.has_valid_token(
                user.id,
                "PasswordReset",
                connection=self.connection
            )
        )

        Token.invalidate_token(
            issued.id,
            issued.token_type,
            self.connection
        )

        self.assertFalse(
            Token.has_valid_token(
                user.id,
                "PasswordReset",
                connection=self.connection
            )
        )

    def test_token_record_validity_and_account_eligibility(self):

        user = self.create_user()

        issued = Token.issue_email_verification(
            user.id,
            self.connection
        )

        # Deliberately create an eligibility mismatch
        # to test the distinction between the two methods.

        cursor = self.connection.cursor()

        try:

            cursor.execute("""
                UPDATE users
                SET email_verified_at = UTC_TIMESTAMP()
                WHERE id = %s
            """, (
                user.id,
            ))

        finally:

            cursor.close()

        self.assertTrue(
            Token.has_valid_token(
                user.id,
                "EmailVerification",
                connection=self.connection
            )
        )

        self.assert_token_unusable(issued)

        self.assert_token_status(
            issued,
            "Valid"
        )


# ============================================================
# TEST ENTRY POINT
# ============================================================

if __name__ == "__main__":

    unittest.main(
        verbosity=2
    )