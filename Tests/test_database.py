
import unittest

from Database.database import get_connection


# ============================================================
# TEST CONFIGURATION
# ============================================================

DATABASE_NAME = "acm_database"

REQUIRED_TABLES = {
    # Existing application tables
    "event_types",
    "events",
    "donors",
    "volunteers",
    "attendees",
    "inventory",
    "inventory_categories",
    "event_inventory",

    # Account management tables
    "users",
    "user_profiles",
    "user_preferences",
    "roles",
    "user_roles",
    "permissions",
    "role_permissions",
    "user_permissions",
    "contributor_categories",
    "contributor_roles",
    "contributor_role_categories",
    "user_contributor_roles",
    "contributor_role_permissions",
    "account_applications",
    "person_restrictions",
    "audit_logs",
    "user_event_preferences",
    "notifications",
    "notification_deliveries",
    "password_reset_tokens",
    "email_verification_tokens",

    # Technical tables
    "schema_migrations"
}

REQUIRED_MIGRATIONS = {
    "001_account_relationships",
    "002_account_session_version",
    "003_initial_account_seed"
}

REQUIRED_ROLES = {
    "Admin",
    "Volunteer",
    "Donor",
    "Attendee"
}

REQUIRED_CONTRIBUTOR_CATEGORIES = {
    "Community Events",
    "Free Markets",
    "Community Cupboards",
    "Community Garden",
    "Administration & Organizational Support"
}


# ============================================================
# BASE DATABASE TEST CLASS
# ============================================================

class DatabaseTestCase(unittest.TestCase):
    """
    Base class for read-only database verification.

    Each test receives its own database connection
    and read-only transaction.

    No test commits database changes.
    """

    def setUp(self):

        self.conn = get_connection()

        self.addCleanup(
            self.conn.close
        )

        self.conn.start_transaction(
            readonly=True
        )

        self.addCleanup(
            self.conn.rollback
        )

        self.cursor = self.conn.cursor()

        self.addCleanup(
            self.cursor.close
        )

    def fetch_one(self, query, parameters=()):

        self.cursor.execute(
            query,
            parameters
        )

        return self.cursor.fetchone()

    def fetch_all(self, query, parameters=()):

        self.cursor.execute(
            query,
            parameters
        )

        return self.cursor.fetchall()

    def get_table_names(self):

        records = self.fetch_all("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s
              AND table_type = 'BASE TABLE'
        """, (
            DATABASE_NAME,
        ))

        return {
            row[0] for row in records
        }

    def get_column(self, table_name, column_name):

        return self.fetch_one("""
            SELECT
                data_type,
                column_type,
                is_nullable,
                column_default,
                extra
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = %s
              AND column_name = %s
        """, (
            DATABASE_NAME,
            table_name,
            column_name
        ))

    def get_role_permissions(self, role_name):

        records = self.fetch_all("""
            SELECT p.name
            FROM role_permissions rp
            JOIN roles r
              ON r.id = rp.role_id
            JOIN permissions p
              ON p.id = rp.permission_id
            WHERE r.name = %s
        """, (
            role_name,
        ))

        return {
            row[0] for row in records
        }

    def assert_unique_index(
        self,
        table_name,
        expected_columns
    ):

        records = self.fetch_all("""
            SELECT
                index_name,
                column_name,
                seq_in_index
            FROM information_schema.statistics
            WHERE table_schema = %s
              AND table_name = %s
              AND non_unique = 0
            ORDER BY index_name, seq_in_index
        """, (
            DATABASE_NAME,
            table_name
        ))

        indexes = {}

        for index_name, column_name, sequence in records:

            indexes.setdefault(
                index_name,
                []
            ).append(column_name)

        self.assertIn(
            list(expected_columns),
            list(indexes.values()),
            f"Missing unique index on "
            f"{table_name}: {expected_columns}"
        )


# ============================================================
# DATABASE CONNECTION TESTS
# ============================================================

class TestDatabaseConnection(DatabaseTestCase):

    def test_database_connection(self):

        self.assertTrue(
            self.conn.is_connected()
        )

    def test_correct_database_selected(self):

        result = self.fetch_one(
            "SELECT DATABASE()"
        )

        self.assertEqual(
            result[0],
            DATABASE_NAME
        )

    def test_database_character_encoding(self):

        result = self.fetch_one("""
            SELECT @@character_set_connection
        """)

        self.assertEqual(
            result[0].lower(),
            "utf8mb4"
        )

    def test_database_timezone(self):

        result = self.fetch_one("""
            SELECT @@session.time_zone
        """)

        self.assertEqual(
            result[0],
            "+00:00"
        )

    def test_autocommit_disabled(self):

        result = self.fetch_one("""
            SELECT @@session.autocommit
        """)

        self.assertEqual(
            result[0],
            0
        )


# ============================================================
# DATABASE STRUCTURE TESTS
# ============================================================

class TestDatabaseStructure(DatabaseTestCase):

    def test_required_tables_exist(self):

        existing_tables = (
            self.get_table_names()
        )

        missing_tables = (
            REQUIRED_TABLES - existing_tables
        )

        self.assertFalse(
            missing_tables,
            f"Missing tables: "
            f"{sorted(missing_tables)}"
        )

    def test_required_tables_use_innodb(self):

        records = self.fetch_all("""
            SELECT table_name, engine
            FROM information_schema.tables
            WHERE table_schema = %s
              AND table_type = 'BASE TABLE'
        """, (
            DATABASE_NAME,
        ))

        engines = dict(records)

        for table_name in sorted(REQUIRED_TABLES):

            with self.subTest(
                table=table_name
            ):

                self.assertEqual(
                    str(
                        engines.get(table_name)
                    ).upper(),
                    "INNODB"
                )

    def test_unique_usernames(self):

        self.assert_unique_index(
            "users",
            ["username"]
        )

    def test_unique_email_addresses(self):

        self.assert_unique_index(
            "users",
            ["email"]
        )

    def test_unique_migration_names(self):

        self.assert_unique_index(
            "schema_migrations",
            ["migration_name"]
        )


# ============================================================
# EXISTING EVENT TABLE TESTS
# ============================================================

class TestEventStructure(DatabaseTestCase):

    def test_required_event_columns(self):

        required_columns = {
            "event_budget",
            "volunteers_needed",
            "volunteer_hours",
            "impact",
            "money_donated",
            "current_budget",
            "current_costs",
            "total_donation_count",
            "dietary_restrictions",
            "food_preferences"
        }

        for column_name in sorted(required_columns):

            with self.subTest(
                column=column_name
            ):

                self.assertIsNotNone(
                    self.get_column(
                        "events",
                        column_name
                    )
                )


# ============================================================
# INVENTORY DATABASE TESTS
# ============================================================

class TestInventoryStructure(DatabaseTestCase):

    def test_inventory_category_is_json(self):

        column = self.get_column(
            "inventory",
            "category"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "json"
        )

        self.assertEqual(
            column[2],
            "NO"
        )

    def test_inventory_categories_are_arrays(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM inventory
            WHERE category IS NULL
               OR JSON_TYPE(category) != 'ARRAY'
        """)

        self.assertEqual(
            result[0],
            0,
            "Inventory contains invalid category arrays."
        )

    def test_inventory_date_received_is_optional(self):

        column = self.get_column(
            "inventory",
            "date_received"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[2],
            "YES"
        )

    def test_inventory_type_columns(self):

        for column_name in (
            "inventory_type",
            "stock_type"
        ):

            with self.subTest(
                column=column_name
            ):

                self.assertIsNotNone(
                    self.get_column(
                        "inventory",
                        column_name
                    )
                )

    def test_event_inventory_tracking_columns(self):

        for column_name in (
            "quantity_allocated",
            "quantity_distributed",
            "quantity_returned",
            "quantity_consumed"
        ):

            with self.subTest(
                column=column_name
            ):

                self.assertIsNotNone(
                    self.get_column(
                        "event_inventory",
                        column_name
                    )
                )


# ============================================================
# ACCOUNT RELATIONSHIP TESTS
# ============================================================

class TestAccountRelationships(DatabaseTestCase):

    def test_person_account_columns(self):

        for table_name in (
            "donors",
            "volunteers",
            "attendees"
        ):

            with self.subTest(
                table=table_name
            ):

                column = self.get_column(
                    table_name,
                    "user_id"
                )

                self.assertIsNotNone(column)

                self.assertEqual(
                    column[0].lower(),
                    "int"
                )

                self.assertNotIn(
                    "unsigned",
                    column[1].lower()
                )

                self.assertEqual(
                    column[2],
                    "YES"
                )

    def test_person_account_foreign_keys(self):

        for table_name in (
            "donors",
            "volunteers",
            "attendees"
        ):

            with self.subTest(
                table=table_name
            ):

                records = self.fetch_all("""
                    SELECT
                        kcu.referenced_table_schema,
                        kcu.referenced_table_name,
                        kcu.referenced_column_name,
                        rc.delete_rule
                    FROM
                        information_schema.key_column_usage kcu
                    JOIN
                        information_schema.referential_constraints rc
                      ON rc.constraint_schema =
                         kcu.constraint_schema
                     AND rc.constraint_name =
                         kcu.constraint_name
                     AND rc.table_name =
                         kcu.table_name
                    WHERE kcu.table_schema = %s
                      AND kcu.table_name = %s
                      AND kcu.column_name = 'user_id'
                      AND kcu.referenced_table_name
                          IS NOT NULL
                """, (
                    DATABASE_NAME,
                    table_name
                ))

                self.assertIn(
                    (
                        DATABASE_NAME,
                        "users",
                        "id",
                        "SET NULL"
                    ),
                    records
                )

    def test_no_orphaned_person_accounts(self):

        for table_name in (
            "donors",
            "volunteers",
            "attendees"
        ):

            with self.subTest(
                table=table_name
            ):

                result = self.fetch_one(
                    f"""
                    SELECT COUNT(*)
                    FROM `{table_name}` person
                    LEFT JOIN users u
                      ON u.id = person.user_id
                    WHERE person.user_id IS NOT NULL
                      AND u.id IS NULL
                    """
                )

                self.assertEqual(
                    result[0],
                    0
                )


# ============================================================
# USER ACCOUNT TESTS
# ============================================================

class TestUserAccounts(DatabaseTestCase):

    def test_session_version_definition(self):

        column = self.get_column(
            "users",
            "session_version"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "int"
        )

        self.assertIn(
            "unsigned",
            column[1].lower()
        )

        self.assertEqual(
            column[2],
            "NO"
        )

        self.assertEqual(
            str(column[3]),
            "1"
        )

    def test_valid_session_versions(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM users
            WHERE session_version IS NULL
               OR session_version < 1
        """)

        self.assertEqual(
            result[0],
            0
        )

    def test_unique_user_profiles(self):

        self.assert_unique_index(
            "user_profiles",
            ["user_id"]
        )

    def test_unique_user_preferences(self):

        self.assert_unique_index(
            "user_preferences",
            ["user_id"]
        )


# ============================================================
# AUTHORIZATION ROLE TESTS
# ============================================================

class TestAuthorizationRoles(DatabaseTestCase):

    def test_required_authorization_roles(self):

        records = self.fetch_all("""
            SELECT name
            FROM roles
        """)

        existing_roles = {
            row[0] for row in records
        }

        self.assertTrue(
            REQUIRED_ROLES.issubset(
                existing_roles
            )
        )

    def test_unique_role_assignments(self):

        self.assert_unique_index(
            "user_roles",
            ["user_id", "role_id"]
        )

    def test_unique_role_permissions(self):

        self.assert_unique_index(
            "role_permissions",
            ["role_id", "permission_id"]
        )

    def test_unique_user_permission_overrides(self):

        self.assert_unique_index(
            "user_permissions",
            ["user_id", "permission_id"]
        )


# ============================================================
# CONTRIBUTOR ROLE TESTS
# ============================================================

class TestContributorRoles(DatabaseTestCase):

    def test_required_contributor_categories(self):

        records = self.fetch_all("""
            SELECT name
            FROM contributor_categories
        """)

        existing_categories = {
            row[0] for row in records
        }

        self.assertTrue(
            REQUIRED_CONTRIBUTOR_CATEGORIES.issubset(
                existing_categories
            )
        )

    def test_contributor_staffing_types(self):

        column = self.get_column(
            "contributor_roles",
            "staffing_type"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "enum"
        )

        self.assertIn(
            "'Single'",
            column[1]
        )

        self.assertIn(
            "'Multiple'",
            column[1]
        )

    def test_primary_role_generated_column(self):

        column = self.get_column(
            "user_contributor_roles",
            "primary_user_id"
        )

        self.assertIsNotNone(column)

        self.assertIn(
            "GENERATED",
            column[4].upper()
        )

    def test_primary_role_unique_constraint(self):

        self.assert_unique_index(
            "user_contributor_roles",
            ["primary_user_id"]
        )

    def test_no_multiple_primary_roles(self):

        records = self.fetch_all("""
            SELECT user_id
            FROM user_contributor_roles
            WHERE is_primary = TRUE
            GROUP BY user_id
            HAVING COUNT(*) > 1
        """)

        self.assertEqual(
            records,
            []
        )

    def test_contributor_permission_eligibility(self):

        records = self.fetch_all("""
            SELECT
                cr.name,
                p.name
            FROM contributor_role_permissions crp
            JOIN contributor_roles cr
              ON cr.id = crp.contributor_role_id
            JOIN permissions p
              ON p.id = crp.permission_id
            WHERE p.contributor_assignable = FALSE
        """)

        self.assertEqual(
            records,
            [],
            "Contributor roles contain "
            "non-assignable permissions."
        )


# ============================================================
# TOKEN SECURITY STRUCTURE TESTS
# ============================================================

class TestTokenStructure(DatabaseTestCase):

    def test_unique_token_hashes(self):

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            with self.subTest(
                table=table_name
            ):

                self.assert_unique_index(
                    table_name,
                    ["token_hash"]
                )

    def test_required_token_columns(self):

        required_columns = {
            "user_id",
            "token_hash",
            "created_at",
            "expires_at",
            "used_at"
        }

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            for column_name in sorted(required_columns):

                with self.subTest(
                    table=table_name,
                    column=column_name
                ):

                    self.assertIsNotNone(
                        self.get_column(
                            table_name,
                            column_name
                        )
                    )

    def test_valid_token_expiration_dates(self):

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            with self.subTest(
                table=table_name
            ):

                result = self.fetch_one(
                    f"""
                    SELECT COUNT(*)
                    FROM `{table_name}`
                    WHERE expires_at <= created_at
                    """
                )

                self.assertEqual(
                    result[0],
                    0
                )


# ============================================================
# DATABASE MIGRATION TESTS
# ============================================================

class TestMigrationTracking(DatabaseTestCase):

    def test_required_migrations_completed(self):

        records = self.fetch_all("""
            SELECT migration_name
            FROM schema_migrations
        """)

        completed_migrations = {
            row[0] for row in records
        }

        missing_migrations = (
            REQUIRED_MIGRATIONS
            - completed_migrations
        )

        self.assertFalse(
            missing_migrations,
            f"Missing migrations: "
            f"{sorted(missing_migrations)}"
        )


# ============================================================
# INITIAL ADMINISTRATOR TESTS
# ============================================================

class TestAdministratorInitialization(DatabaseTestCase):

    def test_administrator_initialization_consistency(self):

        marker = self.fetch_one("""
            SELECT COUNT(*)
            FROM schema_migrations
            WHERE migration_name =
                '004_initial_admin_created'
        """)[0]

        administrator_count = self.fetch_one("""
            SELECT COUNT(DISTINCT u.id)
            FROM users u
            JOIN user_roles ur
              ON ur.user_id = u.id
            JOIN roles r
              ON r.id = ur.role_id
            WHERE r.name = 'Admin'
        """)[0]

        if marker == 0:

            self.assertEqual(
                administrator_count,
                0,
                "An administrator exists without "
                "an initialization marker."
            )

        else:

            self.assertEqual(
                marker,
                1
            )

    def test_active_administrator_after_initialization(self):

        marker = self.fetch_one("""
            SELECT COUNT(*)
            FROM schema_migrations
            WHERE migration_name =
                '004_initial_admin_created'
        """)[0]

        if marker == 0:

            self.skipTest(
                "Initial administrator has not "
                "been created yet."
            )

        active_administrators = self.fetch_one("""
            SELECT COUNT(DISTINCT u.id)
            FROM users u
            JOIN user_roles ur
              ON ur.user_id = u.id
            JOIN roles r
              ON r.id = ur.role_id
            WHERE r.name = 'Admin'
              AND u.account_status = 'Active'
        """)[0]

        self.assertGreaterEqual(
            active_administrators,
            1,
            "No active administrator remains."
        )

    def test_initial_administrator_audit_record(self):

        marker = self.fetch_one("""
            SELECT COUNT(*)
            FROM schema_migrations
            WHERE migration_name =
                '004_initial_admin_created'
        """)[0]

        if marker == 0:

            self.skipTest(
                "Initial administrator has not "
                "been created yet."
            )

        audit_count = self.fetch_one("""
            SELECT COUNT(*)
            FROM audit_logs
            WHERE action = 'INITIAL_ADMIN_CREATED'
        """)[0]

        self.assertEqual(
            audit_count,
            1,
            "Expected exactly one initial "
            "administrator creation audit record."
        )


# ============================================================
# INITIAL SEED BASELINE TESTS
# ============================================================

class TestInitialSeedBaseline(DatabaseTestCase):
    """
    Optional tests for a newly initialized database.

    These tests should not be required to pass after
    administrators customize roles or permissions.
    """

    def setUp(self):

        super().setUp()

        import os

        if os.getenv("ACM_TEST_INITIAL_SEED") != "1":

            self.skipTest(
                "Initial seed baseline testing "
                "is not enabled."
            )

    def test_initial_seed_record_counts(self):

        expected_counts = {
            "roles": 4,
            "permissions": 49,
            "role_permissions": 77,
            "contributor_categories": 5,
            "contributor_roles": 21,
            "contributor_role_categories": 31,
            "contributor_role_permissions": 0,
            "user_contributor_roles": 0,
            "user_permissions": 0
        }

        for table_name, expected in expected_counts.items():

            with self.subTest(
                table=table_name
            ):

                actual = self.fetch_one(
                    f"SELECT COUNT(*) "
                    f"FROM `{table_name}`"
                )[0]

                self.assertEqual(
                    actual,
                    expected
                )

    def test_initial_admin_permissions(self):

        records = self.fetch_all("""
            SELECT name
            FROM permissions
        """)

        all_permissions = {
            row[0] for row in records
        }

        self.assertEqual(
            self.get_role_permissions("Admin"),
            all_permissions
        )

    def test_initial_volunteer_permissions(self):

        expected_permissions = {
            "events.view_public",
            "events.view_internal",
            "volunteers.view_own",
            "donors.view_own",
            "donors.view_all",
            "attendees.view_own",
            "attendees.view_all",
            "inventory.view",
            "statistics.view_public",
            "statistics.view_internal",
            "profile.view_own",
            "profile.edit_own",
            "preferences.view_own",
            "preferences.edit_own"
        }

        self.assertEqual(
            self.get_role_permissions("Volunteer"),
            expected_permissions
        )

    def test_initial_donor_permissions(self):

        expected_permissions = {
            "events.view_public",
            "donors.view_own",
            "statistics.view_public",
            "profile.view_own",
            "profile.edit_own",
            "preferences.view_own",
            "preferences.edit_own"
        }

        self.assertEqual(
            self.get_role_permissions("Donor"),
            expected_permissions
        )

    def test_initial_attendee_permissions(self):

        expected_permissions = {
            "events.view_public",
            "attendees.view_own",
            "statistics.view_public",
            "profile.view_own",
            "profile.edit_own",
            "preferences.view_own",
            "preferences.edit_own"
        }

        self.assertEqual(
            self.get_role_permissions("Attendee"),
            expected_permissions
        )

    def test_initial_contributor_staffing_counts(self):

        records = self.fetch_all("""
            SELECT staffing_type, COUNT(*)
            FROM contributor_roles
            GROUP BY staffing_type
        """)

        staffing_counts = dict(records)

        self.assertEqual(
            staffing_counts,
            {
                "Single": 7,
                "Multiple": 14
            }
        )


# ============================================================
# MAIN TEST EXECUTION
# ============================================================

if __name__ == "__main__":

    unittest.main(
        verbosity=2
    )


# ============================================================
# END OF DATABASE TESTS
# ============================================================
