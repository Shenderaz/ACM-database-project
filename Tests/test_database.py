
import unittest

from Database.database import (
    get_connection,
    get_database_config,
    is_test_mode,
    LIVE_DATABASE_NAME,
    TEST_DATABASE_NAME
)

from Database.run_sql_file import (
    normalize_check_clause,
    normalize_notification_check_clause,
    validate_organization_settings_structure,
    validate_support_availability_structure
)


# ============================================================
# TEST CONFIGURATION
# ============================================================

DATABASE_CONFIG = get_database_config()

DATABASE_NAME = DATABASE_CONFIG["database"]

EXPECTED_DATABASE_NAME = (
    TEST_DATABASE_NAME
    if is_test_mode()
    else LIVE_DATABASE_NAME
)

if DATABASE_NAME != EXPECTED_DATABASE_NAME:

    raise RuntimeError(
        "Invalid database test environment."
    )

REQUIRED_TABLES = {
    # Existing application tables
    "event_types",
    "events",
    "donors",
    "donations",
    "volunteers",
    "attendees",
    "inventory",
    "inventory_categories",
    "event_inventory",
    "contribution_surveys",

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
    "organization_settings",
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
    "003_initial_account_seed",
    "005_application_requested_role",
    "006_notification_channels",
    "007_token_lifecycle",
    "008_notification_delivery_lifecycle",
    "009_event_inventory_integrity",
    "010_donation_precision",
    "011_person_access_permissions",
    "012_attendee_profile_fields",
    "013_individual_event_subscriptions",
    "014_organization_settings",
    "015_support_availability"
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

        if get_database_config() != DATABASE_CONFIG:

            raise RuntimeError(
                "Database configuration changed after "
                "test initialization."
            )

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

        self.cursor.execute(
            "SELECT DATABASE()"
        )

        selected_database = (
            self.cursor.fetchone()[0]
        )

        self.assertEqual(
            selected_database,
            DATABASE_NAME,
            "Unexpected database selected during testing."
        )

        self.assertEqual(
            selected_database,
            EXPECTED_DATABASE_NAME,
            "Database test environment mismatch."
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
# EVENT INVENTORY INTEGRITY TESTS
# ============================================================

class TestEventInventoryIntegrity(DatabaseTestCase):

    def test_event_inventory_unique_allocation(self):

        records = self.fetch_all("""
            SELECT index_name, column_name, sub_part, index_type
            FROM information_schema.statistics
            WHERE table_schema = %s
              AND table_name = 'event_inventory'
              AND non_unique = 0
            ORDER BY index_name, seq_in_index
        """, (
            DATABASE_NAME,
        ))

        indexes = {}

        for name, column, prefix, kind in records:

            indexes.setdefault(name, []).append(
                (column, prefix, kind.upper())
            )

        self.assertTrue(
            any(
                len(rows) == 2
                and set(rows) == {
                    ("event_id", None, "BTREE"),
                    ("inventory_id", None, "BTREE")
                }
                for rows in indexes.values()
            ),
            "Missing unique event inventory allocation index."
        )

    def test_event_inventory_quantity_definitions(self):

        for name in (
            "quantity_allocated",
            "quantity_distributed",
            "quantity_returned",
            "quantity_consumed"
        ):

            with self.subTest(column=name):

                column = self.get_column(
                    "event_inventory",
                    name
                )

                self.assertIsNotNone(column)

                self.assertIn(
                    column[1].lower(),
                    ("int", "int(11)")
                )

                self.assertEqual(column[2], "NO")

                self.assertEqual(str(column[3]), "0")

    def test_event_inventory_enforced_checks(self):

        records = self.fetch_all("""
            SELECT tc.enforced, cc.check_clause
            FROM information_schema.table_constraints tc
            JOIN information_schema.check_constraints cc
              ON cc.constraint_schema = tc.constraint_schema
             AND cc.constraint_name = tc.constraint_name
            WHERE tc.table_schema = %s
              AND tc.table_name = 'event_inventory'
              AND tc.constraint_type = 'CHECK'
        """, (
            DATABASE_NAME,
        ))

        clauses = set()

        for enforced, clause in records:

            if enforced == "YES":

                normalized = "".join(
                    clause.lower().replace("`", "").split()
                )

                while (
                    normalized.startswith("(")
                    and normalized.endswith(")")
                ):

                    normalized = normalized[1:-1]

                clauses.add(normalized)

        for name in (
            "quantity_allocated",
            "quantity_distributed",
            "quantity_returned",
            "quantity_consumed"
        ):

            with self.subTest(column=name):

                self.assertTrue(
                    clauses.intersection({
                        f"{name}>=0",
                        f"0<={name}"
                    })
                )

        self.assertTrue(
            clauses.intersection({
                "quantity_distributed<=quantity_allocated",
                "quantity_allocated>=quantity_distributed"
            })
        )

    def test_no_duplicate_event_inventory_allocations(self):

        records = self.fetch_all("""
            SELECT event_id, inventory_id
            FROM event_inventory
            GROUP BY event_id, inventory_id
            HAVING COUNT(*) > 1
        """)

        self.assertEqual(records, [])

    def test_valid_event_inventory_quantities(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM event_inventory
            WHERE quantity_allocated IS NULL
               OR quantity_distributed IS NULL
               OR quantity_returned IS NULL
               OR quantity_consumed IS NULL
               OR quantity_allocated < 0
               OR quantity_distributed < 0
               OR quantity_returned < 0
               OR quantity_consumed < 0
               OR quantity_distributed > quantity_allocated
        """)

        self.assertEqual(result[0], 0)

    def test_event_inventory_foreign_keys(self):

        records = self.fetch_all("""
            SELECT kcu.column_name,
                   kcu.referenced_table_schema,
                   kcu.referenced_table_name,
                   kcu.referenced_column_name,
                   rc.delete_rule
            FROM information_schema.key_column_usage kcu
            JOIN information_schema.referential_constraints rc
              ON rc.constraint_schema = kcu.constraint_schema
             AND rc.constraint_name = kcu.constraint_name
             AND rc.table_name = kcu.table_name
            WHERE kcu.table_schema = %s
              AND kcu.table_name = 'event_inventory'
              AND kcu.referenced_table_name IS NOT NULL
        """, (
            DATABASE_NAME,
        ))

        self.assertEqual(
            set(records),
            {
                ("event_id", DATABASE_NAME, "events", "id", "CASCADE"),
                ("inventory_id", DATABASE_NAME, "inventory", "id", "CASCADE")
            }
        )

    def test_no_orphaned_event_inventory_records(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM event_inventory ei
            LEFT JOIN events e ON e.id = ei.event_id
            LEFT JOIN inventory i ON i.id = ei.inventory_id
            WHERE e.id IS NULL OR i.id IS NULL
        """)

        self.assertEqual(result[0], 0)


# ============================================================
# ACCOUNT RELATIONSHIP TESTS
# ============================================================

class TestDonationStructure(DatabaseTestCase):

    def test_donation_amount_definitions(self):
        for table, name, expected in (
            ("donors", "amount_donated", "decimal(15,2)"),
            ("donations", "amount", "decimal(10,2)"),
        ):
            with self.subTest(table=table, column=name):
                column = self.get_column(table, name)
                self.assertIsNotNone(column)
                self.assertEqual(column[1].lower(), expected)
                self.assertEqual(column[2], "NO")
                self.assertIn(str(column[3]), ("0", "0.0", "0.00"))
                self.assertFalse(column[4])


class TestAttendeeStructure(DatabaseTestCase):

    def test_attendee_profile_column_definitions(self):
        for name, expected in (
            ("name", ("varchar", "varchar(150)", "YES", None, "")),
            ("volunteer_interest", ("tinyint", "tinyint(1)", "NO", "0", "")),
            ("first_shared_at", ("date", "date", "YES", None, "")),
        ):
            with self.subTest(column=name):
                column = self.get_column("attendees", name)
                self.assertIsNotNone(column)
                self.assertEqual(
                    (column[0].lower(), column[1].lower(), column[2],
                     None if column[3] is None else str(column[3]), column[4]),
                    expected
                )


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
# ACCOUNT APPLICATION TESTS
# ============================================================

class TestAccountApplications(DatabaseTestCase):

    def test_requested_role_column_definition(self):

        column = self.get_column(
            "account_applications",
            "requested_role_id"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "int"
        )

        self.assertIn(
            column[1].lower(),
            ("int", "int(11)")
        )

        self.assertEqual(
            column[2],
            "NO"
        )

        self.assertIsNone(
            column[3]
        )

        self.assertFalse(
            column[4]
        )

    def test_requested_role_foreign_key(self):

        records = self.fetch_all("""
            SELECT
                kcu.column_name,
                kcu.referenced_table_schema,
                kcu.referenced_table_name,
                kcu.referenced_column_name,
                rc.delete_rule
            FROM information_schema.key_column_usage kcu
            JOIN information_schema.referential_constraints rc
              ON rc.constraint_schema = kcu.constraint_schema
             AND rc.constraint_name = kcu.constraint_name
             AND rc.table_name = kcu.table_name
            WHERE kcu.table_schema = %s
              AND kcu.table_name = 'account_applications'
              AND kcu.constraint_name =
                  'fk_application_requested_role'
            ORDER BY kcu.ordinal_position
        """, (
            DATABASE_NAME,
        ))

        self.assertEqual(
            records,
            [
                (
                    "requested_role_id",
                    DATABASE_NAME,
                    "roles",
                    "id",
                    "RESTRICT"
                )
            ]
        )

    def test_required_application_indexes(self):

        expected_indexes = {
            "idx_application_requested_role": [
                "requested_role_id"
            ],
            "idx_application_user_role_status": [
                "user_id",
                "requested_role_id",
                "application_status"
            ]
        }

        for index_name, expected_columns in (
            expected_indexes.items()
        ):

            with self.subTest(
                index=index_name
            ):

                records = self.fetch_all("""
                    SELECT
                        column_name,
                        non_unique,
                        sub_part,
                        index_type
                    FROM information_schema.statistics
                    WHERE table_schema = %s
                      AND table_name = 'account_applications'
                      AND index_name = %s
                    ORDER BY seq_in_index
                """, (
                    DATABASE_NAME,
                    index_name
                ))

                actual_columns = [
                    row[0] for row in records
                ]

                self.assertEqual(
                    actual_columns,
                    expected_columns
                )

                for record in records:

                    self.assertEqual(
                        record[1],
                        1
                    )

                    self.assertIsNone(
                        record[2]
                    )

                    self.assertEqual(
                        record[3].upper(),
                        "BTREE"
                    )

    def test_only_volunteer_role_applications(self):

        records = self.fetch_all("""
            SELECT
                a.id,
                a.requested_role_id,
                r.name
            FROM account_applications a
            LEFT JOIN roles r
              ON r.id = a.requested_role_id
            WHERE r.id IS NULL
               OR r.name <> 'Volunteer'
        """)

        self.assertEqual(
            records,
            [],
            "Account applications contain invalid or "
            "non-Volunteer authorization roles."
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
# NOTIFICATION CHANNEL TESTS
# ============================================================

class TestNotificationChannels(DatabaseTestCase):

    def test_sms_notification_column_definition(self):

        column = self.get_column(
            "user_preferences",
            "sms_notifications"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "tinyint"
        )

        self.assertEqual(
            column[1].lower(),
            "tinyint(1)"
        )

        self.assertEqual(
            column[2],
            "NO"
        )

        self.assertEqual(
            str(column[3]),
            "0"
        )

        self.assertFalse(
            column[4]
        )

    def test_phone_verification_column_definition(self):

        column = self.get_column(
            "user_profiles",
            "phone_verified_at"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "datetime"
        )

        self.assertEqual(
            column[1].lower(),
            "datetime"
        )

        self.assertEqual(
            column[2],
            "YES"
        )

        self.assertIsNone(
            column[3]
        )

        self.assertFalse(
            column[4]
        )

    def test_valid_sms_notification_preferences(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM user_preferences
            WHERE sms_notifications IS NULL
               OR sms_notifications NOT IN (0, 1)
        """)

        self.assertEqual(
            result[0],
            0,
            "Invalid SMS notification preferences found."
        )

    def test_valid_phone_verification_records(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM user_profiles
            WHERE phone_verified_at IS NOT NULL
              AND (
                  phone IS NULL
                  OR TRIM(phone) = ''
              )
        """)

        self.assertEqual(
            result[0],
            0,
            "Verified phone records exist without "
            "a phone number."
        )

    def test_notification_delivery_channels(self):

        column = self.get_column(
            "notification_deliveries",
            "channel"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "enum"
        )

        self.assertEqual(
            column[1],
            "enum('Email','SMS')"
        )

        self.assertEqual(
            column[2],
            "NO"
        )


# ============================================================
# NOTIFICATION DELIVERY LIFECYCLE TESTS
# ============================================================

class TestNotificationDeliveryLifecycle(DatabaseTestCase):

    # ----------------------------------------
    # Required notification columns
    # ----------------------------------------

    def test_required_notification_columns(self):

        required_columns = {
            "notifications": {
                "id",
                "user_id",
                "event_id",
                "title",
                "message",
                "notification_type",
                "in_app_visible",
                "is_read",
                "created_at",
                "read_at"
            },

            "notification_deliveries": {
                "id",
                "notification_id",
                "channel",
                "delivery_status",
                "attempt_count",
                "created_at",
                "last_attempt_at",
                "next_attempt_at",
                "sent_at",
                "cancelled_at",
                "processing_started_at",
                "claim_token",
                "provider_message_id",
                "error_message"
            }
        }

        for table_name, columns in required_columns.items():

            for column_name in sorted(columns):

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

    # ----------------------------------------
    # Notification visibility and read status
    # ----------------------------------------

    def test_notification_boolean_definitions(self):

        expected_defaults = {
            "in_app_visible": "1",
            "is_read": "0"
        }

        for column_name, default in (
            expected_defaults.items()
        ):

            with self.subTest(column=column_name):

                column = self.get_column(
                    "notifications",
                    column_name
                )

                self.assertIsNotNone(column)

                self.assertEqual(
                    column[0].lower(),
                    "tinyint"
                )

                self.assertEqual(
                    column[1].lower(),
                    "tinyint(1)"
                )

                self.assertEqual(column[2], "NO")

                self.assertEqual(
                    str(column[3]),
                    default
                )

                self.assertFalse(column[4])

    # ----------------------------------------
    # Delivery status enumeration
    # ----------------------------------------

    def test_delivery_status_definition(self):

        column = self.get_column(
            "notification_deliveries",
            "delivery_status"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "enum"
        )

        self.assertEqual(
            column[1],
            "enum('Pending','Processing','Sent',"
            "'Failed','Cancelled')"
        )

        self.assertEqual(column[2], "NO")

        self.assertEqual(column[3], "Pending")

        self.assertFalse(column[4])

    # ----------------------------------------
    # Delivery attempt counter
    # ----------------------------------------

    def test_delivery_attempt_count_definition(self):

        column = self.get_column(
            "notification_deliveries",
            "attempt_count"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[0].lower(),
            "int"
        )

        self.assertIn(
            column[1].lower(),
            ("int", "int(11)")
        )

        self.assertEqual(column[2], "NO")

        self.assertEqual(
            str(column[3]),
            "0"
        )

        self.assertFalse(column[4])

    # ----------------------------------------
    # Creation timestamps
    # ----------------------------------------

    def test_notification_creation_timestamps(self):

        for table_name in (
            "notifications",
            "notification_deliveries"
        ):

            with self.subTest(table=table_name):

                column = self.get_column(
                    table_name,
                    "created_at"
                )

                self.assertIsNotNone(column)

                self.assertEqual(
                    column[1].lower(),
                    "datetime"
                )

                self.assertEqual(column[2], "NO")

                self.assertIn(
                    str(column[3]).upper(),
                    (
                        "CURRENT_TIMESTAMP",
                        "CURRENT_TIMESTAMP()"
                    )
                )

                self.assertIn(
                    column[4].upper(),
                    (
                        "",
                        "DEFAULT_GENERATED"
                    )
                )

    # ----------------------------------------
    # Optional lifecycle timestamps
    # ----------------------------------------

    def test_notification_lifecycle_timestamps(self):

        expected_columns = {
            "notifications": (
                "read_at",
            ),

            "notification_deliveries": (
                "last_attempt_at",
                "next_attempt_at",
                "sent_at",
                "cancelled_at",
                "processing_started_at"
            )
        }

        for table_name, columns in (
            expected_columns.items()
        ):

            for column_name in columns:

                with self.subTest(
                    table=table_name,
                    column=column_name
                ):

                    column = self.get_column(
                        table_name,
                        column_name
                    )

                    self.assertIsNotNone(column)

                    self.assertEqual(
                        column[1].lower(),
                        "datetime"
                    )

                    self.assertEqual(column[2], "YES")

                    self.assertIsNone(column[3])

                    self.assertFalse(column[4])

    # ----------------------------------------
    # Delivery claim token
    # ----------------------------------------

    def test_delivery_claim_token_definition(self):

        column = self.fetch_one("""
            SELECT
                column_type,
                is_nullable,
                column_default,
                extra,
                character_set_name,
                collation_name
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = 'notification_deliveries'
              AND column_name = 'claim_token'
        """, (
            DATABASE_NAME,
        ))

        self.assertIsNotNone(column)

        self.assertEqual(
            column,
            (
                "char(64)",
                "YES",
                None,
                "",
                "ascii",
                "ascii_bin"
            )
        )

    # ----------------------------------------
    # Provider message identifier
    # ----------------------------------------

    def test_provider_message_id_definition(self):

        column = self.get_column(
            "notification_deliveries",
            "provider_message_id"
        )

        self.assertIsNotNone(column)

        self.assertEqual(
            column[1].lower(),
            "varchar(255)"
        )

        self.assertEqual(column[2], "YES")

        self.assertIsNone(column[3])

        self.assertFalse(column[4])

    # ----------------------------------------
    # Primary keys
    # ----------------------------------------

    def test_notification_primary_keys(self):

        for table_name in (
            "notifications",
            "notification_deliveries"
        ):

            with self.subTest(table=table_name):

                records = self.fetch_all("""
                    SELECT column_name
                    FROM information_schema.statistics
                    WHERE table_schema = %s
                      AND table_name = %s
                      AND index_name = 'PRIMARY'
                      AND non_unique = 0
                    ORDER BY seq_in_index
                """, (
                    DATABASE_NAME,
                    table_name
                ))

                self.assertEqual(
                    records,
                    [("id",)]
                )

                column = self.get_column(
                    table_name,
                    "id"
                )

                self.assertIsNotNone(column)

                self.assertIn(
                    column[1].lower(),
                    ("bigint", "bigint(20)")
                )

                self.assertEqual(column[2], "NO")

                self.assertEqual(
                    column[4].lower(),
                    "auto_increment"
                )

    # ----------------------------------------
    # Notification foreign keys
    # ----------------------------------------

    def test_notification_foreign_keys(self):

        expected_relationships = (
            (
                "notifications",
                "user_id",
                "users",
                "CASCADE"
            ),
            (
                "notifications",
                "event_id",
                "events",
                "SET NULL"
            ),
            (
                "notification_deliveries",
                "notification_id",
                "notifications",
                "CASCADE"
            )
        )

        for (
            table_name,
            column_name,
            referenced_table,
            delete_rule
        ) in expected_relationships:

            with self.subTest(
                table=table_name,
                column=column_name
            ):

                records = self.fetch_all("""
                    SELECT
                        kcu.referenced_table_schema,
                        kcu.referenced_table_name,
                        kcu.referenced_column_name,
                        rc.delete_rule
                    FROM information_schema.key_column_usage kcu
                    JOIN information_schema.referential_constraints rc
                      ON rc.constraint_schema =
                         kcu.constraint_schema
                     AND rc.constraint_name =
                         kcu.constraint_name
                     AND rc.table_name =
                         kcu.table_name
                    WHERE kcu.table_schema = %s
                      AND kcu.table_name = %s
                      AND kcu.column_name = %s
                      AND kcu.referenced_table_name
                          IS NOT NULL
                """, (
                    DATABASE_NAME,
                    table_name,
                    column_name
                ))

                self.assertEqual(
                    records,
                    [
                        (
                            DATABASE_NAME,
                            referenced_table,
                            "id",
                            delete_rule
                        )
                    ]
                )

    # ----------------------------------------
    # Foreign key column definitions
    # ----------------------------------------

    def test_notification_relationship_columns(self):

        expected_columns = (
            (
                "notifications",
                "user_id",
                ("int", "int(11)"),
                "NO"
            ),
            (
                "notifications",
                "event_id",
                ("int", "int(11)"),
                "YES"
            ),
            (
                "notification_deliveries",
                "notification_id",
                ("bigint", "bigint(20)"),
                "NO"
            )
        )

        for (
            table_name,
            column_name,
            expected_types,
            nullable
        ) in expected_columns:

            with self.subTest(
                table=table_name,
                column=column_name
            ):

                column = self.get_column(
                    table_name,
                    column_name
                )

                self.assertIsNotNone(column)

                self.assertIn(
                    column[1].lower(),
                    expected_types
                )

                self.assertEqual(
                    column[2],
                    nullable
                )

                self.assertFalse(column[4])

    # ----------------------------------------
    # One delivery per notification and channel
    # ----------------------------------------

    def test_unique_notification_delivery_channels(self):

        records = self.fetch_all("""
            SELECT
                index_name,
                column_name,
                sub_part
            FROM information_schema.statistics
            WHERE table_schema = %s
              AND table_name = 'notification_deliveries'
              AND non_unique = 0
            ORDER BY index_name, seq_in_index
        """, (
            DATABASE_NAME,
        ))

        indexes = {}

        for name, column, prefix in records:

            indexes.setdefault(
                name,
                []
            ).append(
                (column, prefix)
            )

        self.assertIn(
            [
                ("notification_id", None),
                ("channel", None)
            ],
            list(indexes.values())
        )

    # ----------------------------------------
    # Required lifecycle indexes
    # ----------------------------------------

    def test_required_notification_indexes(self):

        expected_indexes = {
            "notifications": {
                "idx_user_notification_history": (
                    "user_id",
                    "in_app_visible",
                    "created_at",
                    "id"
                ),

                "idx_user_notifications": (
                    "user_id",
                    "in_app_visible",
                    "is_read",
                    "created_at",
                    "id"
                )
            },

            "notification_deliveries": {
                "idx_delivery_status": (
                    "delivery_status",
                    "next_attempt_at",
                    "id"
                ),

                "idx_delivery_processing": (
                    "delivery_status",
                    "processing_started_at"
                ),

                "idx_delivery_channel_status": (
                    "channel",
                    "delivery_status",
                    "next_attempt_at"
                ),

                "idx_delivery_provider_message": (
                    "channel",
                    "provider_message_id"
                )
            }
        }

        for table_name, indexes in (
            expected_indexes.items()
        ):

            for index_name, columns in indexes.items():

                with self.subTest(
                    table=table_name,
                    index=index_name
                ):

                    records = self.fetch_all("""
                        SELECT
                            column_name,
                            non_unique,
                            sub_part,
                            index_type,
                            is_visible,
                            collation
                        FROM information_schema.statistics
                        WHERE table_schema = %s
                          AND table_name = %s
                          AND index_name = %s
                        ORDER BY seq_in_index
                    """, (
                        DATABASE_NAME,
                        table_name,
                        index_name
                    ))

                    self.assertEqual(
                        [row[0] for row in records],
                        list(columns)
                    )

                    for record in records:

                        self.assertEqual(record[1], 1)

                        self.assertIsNone(record[2])

                        self.assertEqual(
                            record[3].upper(),
                            "BTREE"
                        )

                        self.assertEqual(record[4], "YES")

                        self.assertEqual(record[5], "A")

    # ----------------------------------------
    # Expected lifecycle CHECK constraints
    # ----------------------------------------

    @staticmethod
    def get_expected_notification_constraints():

        return {
            "notifications": {

                "chk_notification_visibility": (
                    "in_app_visible IN (0, 1)"
                ),

                "chk_notification_read_status": (
                    "(is_read = FALSE "
                    "AND read_at IS NULL) "
                    "OR "
                    "(is_read = TRUE "
                    "AND read_at IS NOT NULL "
                    "AND read_at >= created_at)"
                ),

                "chk_notification_external_read": (
                    "in_app_visible = TRUE "
                    "OR is_read = FALSE"
                )
            },

            "notification_deliveries": {

                "chk_delivery_attempt_count": (
                    "attempt_count >= 0"
                ),

                "chk_delivery_attempt_timestamp": (
                    "last_attempt_at IS NULL "
                    "OR last_attempt_at >= created_at"
                ),

                "chk_delivery_retry_timestamp": (
                    "next_attempt_at IS NULL "
                    "OR ("
                    "next_attempt_at >= created_at "
                    "AND ("
                    "last_attempt_at IS NULL "
                    "OR next_attempt_at >= last_attempt_at"
                    ")"
                    ")"
                ),

                "chk_delivery_retry_status": (
                    "next_attempt_at IS NULL "
                    "OR delivery_status IN ('Pending', 'Failed')"
                ),

                "chk_delivery_processing": (
                    "("
                    "delivery_status = 'Processing' "
                    "AND processing_started_at IS NOT NULL "
                    "AND processing_started_at >= created_at "
                    "AND claim_token IS NOT NULL "
                    "AND CHAR_LENGTH(claim_token) = 64"
                    ") "
                    "OR ("
                    "delivery_status != 'Processing' "
                    "AND processing_started_at IS NULL "
                    "AND claim_token IS NULL"
                    ")"
                ),

                "chk_delivery_sent_status": (
                    "("
                    "delivery_status = 'Sent' "
                    "AND sent_at IS NOT NULL "
                    "AND sent_at >= created_at"
                    ") "
                    "OR ("
                    "delivery_status != 'Sent' "
                    "AND sent_at IS NULL"
                    ")"
                ),

                "chk_delivery_cancelled_status": (
                    "("
                    "delivery_status = 'Cancelled' "
                    "AND cancelled_at IS NOT NULL "
                    "AND cancelled_at >= created_at"
                    ") "
                    "OR ("
                    "delivery_status != 'Cancelled' "
                    "AND cancelled_at IS NULL"
                    ")"
                )
            }
        }

    # ----------------------------------------
    # Verify enforced CHECK definitions
    # ----------------------------------------

    def test_notification_lifecycle_check_constraints(self):

        expected = (
            self.get_expected_notification_constraints()
        )

        for table_name, constraints in expected.items():

            records = self.fetch_all("""
                SELECT
                    tc.constraint_name,
                    tc.enforced,
                    cc.check_clause
                FROM information_schema.table_constraints tc
                JOIN information_schema.check_constraints cc
                  ON cc.constraint_schema =
                     tc.constraint_schema
                 AND cc.constraint_name =
                     tc.constraint_name
                WHERE tc.table_schema = %s
                  AND tc.table_name = %s
                  AND tc.constraint_type = 'CHECK'
            """, (
                DATABASE_NAME,
                table_name
            ))

            actual = {
                name: (enforced, clause)
                for name, enforced, clause in records
            }

            for name, expected_clause in constraints.items():

                with self.subTest(
                    table=table_name,
                    constraint=name
                ):

                    self.assertIn(name, actual)

                    enforced, actual_clause = actual[name]

                    self.assertEqual(
                        enforced,
                        "YES"
                    )

                    self.assertEqual(
                        normalize_notification_check_clause(
                            actual_clause
                        ),
                        normalize_notification_check_clause(
                            expected_clause
                        )
                    )

    # ----------------------------------------
    # Existing lifecycle record consistency
    # ----------------------------------------

    def test_valid_notification_lifecycle_records(self):

        expected = (
            self.get_expected_notification_constraints()
        )

        for table_name, constraints in expected.items():

            for name, clause in constraints.items():

                with self.subTest(
                    table=table_name,
                    constraint=name
                ):

                    result = self.fetch_one(
                        f"""
                        SELECT COUNT(*)
                        FROM `{table_name}`
                        WHERE ({clause}) IS NOT TRUE
                        """
                    )

                    self.assertEqual(
                        result[0],
                        0,
                        f"Invalid records for {name}"
                    )

    # ----------------------------------------
    # Valid delivery statuses and channels
    # ----------------------------------------

    def test_valid_delivery_statuses_and_channels(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM notification_deliveries
            WHERE delivery_status IS NULL
               OR delivery_status NOT IN (
                   'Pending',
                   'Processing',
                   'Sent',
                   'Failed',
                   'Cancelled'
               )
               OR channel IS NULL
               OR channel NOT IN (
                   'Email',
                   'SMS'
               )
        """)

        self.assertEqual(result[0], 0)

    # ----------------------------------------
    # Duplicate notification deliveries
    # ----------------------------------------

    def test_no_duplicate_notification_deliveries(self):

        records = self.fetch_all("""
            SELECT
                notification_id,
                channel
            FROM notification_deliveries
            GROUP BY notification_id, channel
            HAVING COUNT(*) > 1
        """)

        self.assertEqual(records, [])

    # ----------------------------------------
    # Orphaned notification records
    # ----------------------------------------

    def test_no_orphaned_notification_records(self):

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM notifications n
            LEFT JOIN users u
              ON u.id = n.user_id
            LEFT JOIN events e
              ON e.id = n.event_id
            WHERE u.id IS NULL
               OR (
                   n.event_id IS NOT NULL
                   AND e.id IS NULL
               )
        """)

        self.assertEqual(result[0], 0)

        result = self.fetch_one("""
            SELECT COUNT(*)
            FROM notification_deliveries nd
            LEFT JOIN notifications n
              ON n.id = nd.notification_id
            WHERE n.id IS NULL
        """)

        self.assertEqual(result[0], 0)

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
            "id",
            "user_id",
            "token_hash",
            "created_at",
            "expires_at",
            "used_at",
            "invalidated_at"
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

    def test_token_invalidation_column_definition(self):

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            with self.subTest(
                table=table_name
            ):

                column = self.get_column(
                    table_name,
                    "invalidated_at"
                )

                self.assertIsNotNone(column)

                self.assertEqual(
                    column[0].lower(),
                    "datetime"
                )

                self.assertEqual(
                    column[1].lower(),
                    "datetime"
                )

                self.assertEqual(
                    column[2],
                    "YES"
                )

                self.assertIsNone(
                    column[3]
                )

                self.assertFalse(
                    column[4]
                )

    def test_token_consumption_column_definition(self):

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            with self.subTest(
                table=table_name
            ):

                column = self.get_column(
                    table_name,
                    "used_at"
                )

                self.assertIsNotNone(column)

                self.assertEqual(
                    column[0].lower(),
                    "datetime"
                )

                self.assertEqual(
                    column[1].lower(),
                    "datetime"
                )

                self.assertEqual(
                    column[2],
                    "YES"
                )

                self.assertIsNone(
                    column[3]
                )

                self.assertFalse(
                    column[4]
                )

    def test_token_lifetime_column_definitions(self):

        for table_name in (
            "password_reset_tokens",
            "email_verification_tokens"
        ):

            for column_name in (
                "created_at",
                "expires_at"
            ):

                with self.subTest(
                    table=table_name,
                    column=column_name
                ):

                    column = self.get_column(
                        table_name,
                        column_name
                    )

                    self.assertIsNotNone(column)

                    self.assertEqual(
                        column[0].lower(),
                        "datetime"
                    )

                    self.assertEqual(
                        column[1].lower(),
                        "datetime"
                    )

                    self.assertEqual(
                        column[2],
                        "NO"
                    )

                    if column_name == "created_at":

                        self.assertIn(
                            str(column[3]).upper(),
                            (
                                "CURRENT_TIMESTAMP",
                                "CURRENT_TIMESTAMP()"
                            )
                        )

                        self.assertIn(
                            column[4].upper(),
                            (
                                "",
                                "DEFAULT_GENERATED"
                            )
                        )

                    else:

                        self.assertIsNone(
                            column[3]
                        )

                        self.assertFalse(
                            column[4]
                        )

    def test_token_lifecycle_check_constraints(self):

        token_tables = {
            "password_reset_tokens": "password_reset",
            "email_verification_tokens": "email_verification"
        }

        for table_name, prefix in token_tables.items():

            expected_constraints = {

                f"chk_{prefix}_expiration": (
                    "expires_at > created_at"
                ),

                f"chk_{prefix}_lifecycle": (
                    "used_at IS NULL "
                    "OR invalidated_at IS NULL"
                ),

                f"chk_{prefix}_used_at": (
                    "used_at IS NULL "
                    "OR ("
                    "used_at >= created_at "
                    "AND used_at < expires_at"
                    ")"
                ),

                f"chk_{prefix}_invalidated_at": (
                    "invalidated_at IS NULL "
                    "OR invalidated_at >= created_at"
                )
            }

            records = self.fetch_all("""
                SELECT
                    tc.constraint_name,
                    tc.enforced,
                    cc.check_clause
                FROM information_schema.table_constraints tc
                JOIN information_schema.check_constraints cc
                  ON cc.constraint_schema =
                     tc.constraint_schema
                 AND cc.constraint_name =
                     tc.constraint_name
                WHERE tc.table_schema = %s
                  AND tc.table_name = %s
                  AND tc.constraint_type = 'CHECK'
            """, (
                DATABASE_NAME,
                table_name
            ))

            actual_constraints = {
                name: (enforced, clause)
                for name, enforced, clause in records
            }

            for constraint_name, expected_clause in (
                expected_constraints.items()
            ):

                with self.subTest(
                    table=table_name,
                    constraint=constraint_name
                ):

                    self.assertIn(
                        constraint_name,
                        actual_constraints,
                        f"Missing token CHECK constraint: "
                        f"{constraint_name}"
                    )

                    enforced, actual_clause = (
                        actual_constraints[constraint_name]
                    )

                    self.assertEqual(
                        enforced,
                        "YES",
                        f"CHECK constraint is not enforced: "
                        f"{constraint_name}"
                    )

                    self.assertEqual(
                        normalize_check_clause(actual_clause),
                        normalize_check_clause(expected_clause),
                        f"Incompatible CHECK constraint: "
                        f"{constraint_name}"
                    )

    def test_no_conflicting_token_lifecycle_records(self):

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
                    WHERE used_at IS NOT NULL
                      AND invalidated_at IS NOT NULL
                    """
                )

                self.assertEqual(
                    result[0],
                    0,
                    f"{table_name} contains tokens marked "
                    f"as both consumed and invalidated."
                )

    def test_valid_token_consumption_dates(self):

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
                    WHERE used_at IS NOT NULL
                      AND (
                          used_at < created_at
                          OR used_at >= expires_at
                      )
                    """
                )

                self.assertEqual(
                    result[0],
                    0,
                    f"{table_name} contains invalid "
                    f"token consumption timestamps."
                )

    def test_valid_token_invalidation_dates(self):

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
                    WHERE invalidated_at IS NOT NULL
                      AND invalidated_at < created_at
                    """
                )

                self.assertEqual(
                    result[0],
                    0,
                    f"{table_name} contains invalid "
                    f"token invalidation timestamps."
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

        if not is_test_mode():
            self.skipTest("Initial seed baseline requires ACM_TEST_MODE=1.")

        if os.getenv("ACM_TEST_INITIAL_SEED") != "1":

            self.skipTest(
                "Initial seed baseline testing "
                "is not enabled."
            )

    def test_initial_seed_record_counts(self):

        expected_counts = {
            "roles": 4,
            "permissions": 50,
            "role_permissions": 81,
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
            "attendees.create",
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
            "attendees.view_own",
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
            "donors.view_own",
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

class TestOrganizationSettings(DatabaseTestCase):

    def test_organization_settings_structure(self):

        validate_organization_settings_structure(
            self.cursor
        )

    def test_support_availability_structure(self):

        validate_support_availability_structure(self.cursor)

    def test_organization_permission_is_protected(self):

        from Model.permission_model import Permission

        self.assertTrue(
            Permission.is_protected_permission(
                "organization.manage_settings"
            )
        )


if __name__ == "__main__":

    unittest.main(
        verbosity=2
    )


# ============================================================
# END OF DATABASE TESTS
# ============================================================
