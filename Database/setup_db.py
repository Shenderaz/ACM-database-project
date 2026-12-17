import json
from pathlib import Path

import mysql.connector

from Database.database import (
    get_database_config,
    is_test_mode,
    LIVE_DATABASE_NAME,
    TEST_DATABASE_NAME
)

from Database.run_sql_file import (
    update_events_table,
    update_inventory_tables,
    update_event_inventory_integrity,
    update_donation_precision,
    update_account_tables,
    create_migration_tracking_table,
    seed_account_tables,
    update_person_access_permissions,
    column_exists,
    acquire_migration_lock,
    release_migration_lock,
    validate_application_role_structure,
    validate_notification_channel_structure,
    validate_token_lifecycle_structure,
    validate_notification_delivery_structure,
    validate_event_inventory_structure,
    validate_donation_precision_structure,
    migration_exists,
    APPLICATION_ROLE_MIGRATION,
    NOTIFICATION_CHANNEL_MIGRATION,
    TOKEN_LIFECYCLE_MIGRATION,
    NOTIFICATION_DELIVERY_MIGRATION,
    EVENT_INVENTORY_MIGRATION,
    DONATION_PRECISION_MIGRATION,
    PERSON_ACCESS_MIGRATION,
    ATTENDEE_PROFILE_MIGRATION,
    update_attendee_profile_fields,
    validate_attendee_profile_structure,
    EVENT_SUBSCRIPTION_MIGRATION,
    update_event_subscriptions,
    validate_event_subscription_structure,
    ORGANIZATION_SETTINGS_MIGRATION,
    update_organization_settings,
    validate_organization_settings_structure,
    SUPPORT_AVAILABILITY_MIGRATION,
    update_support_availability,
    validate_support_availability_structure
)


# ============================================================
# DATABASE CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = BASE_DIR / "schema"

DATABASE_CONFIG = get_database_config()

DATABASE_NAME = DATABASE_CONFIG["database"]

DATABASE_SETUP_LOCK = (
    f"{DATABASE_NAME}.database_setup"
)


# ============================================================
# DATABASE SETUP SAFETY
# ============================================================

def validate_setup_environment():
    """
    Verify that database setup is targeting the
    correct environment before executing SQL.
    """

    current_config = get_database_config()

    if current_config != DATABASE_CONFIG:

        raise RuntimeError(
            "Database configuration changed after "
            "setup initialization."
        )

    if is_test_mode():

        if DATABASE_NAME != TEST_DATABASE_NAME:

            raise RuntimeError(
                "Test setup must target the isolated "
                "test database."
            )

    else:

        if DATABASE_NAME != LIVE_DATABASE_NAME:

            raise RuntimeError(
                "Live setup must target acm_database."
            )


def validate_selected_database(cursor):
    """
    Verify the currently selected MySQL database.
    """

    cursor.execute("SELECT DATABASE()")

    selected_database = cursor.fetchone()[0]

    if selected_database != DATABASE_NAME:

        raise RuntimeError(
            f"Unexpected database selected: "
            f"{selected_database}. "
            f"Expected: {DATABASE_NAME}."
        )

# ============================================================
# SQL FILE EXECUTION
# ============================================================

def run_sql_file(cursor, filename):
    """
    Execute a SQL file from the database schema directory.
    """

    file_path = SCHEMA_DIR / filename

    if not file_path.is_file():

        raise FileNotFoundError(
            f"SQL file not found: {file_path}"
        )

    sql = file_path.read_text(encoding="utf-8")

    if not sql.strip():

        raise RuntimeError(
            f"SQL file is empty: {filename}"
        )

    # Execute all SQL statements in the file.

    cursor.execute(sql)

    # Consume results from each statement.

    while cursor.nextset():
        pass

    print(f"Executed {filename}")


# ============================================================
# INVENTORY CATEGORY NORMALIZATION
# ============================================================

def normalize_inventory_categories(category):
    """
    Convert a legacy inventory category value into a list.

    Existing JSON arrays are preserved when valid.

    Plain text category names are converted into
    single-element lists.
    """

    if category is None:
        return []

    if not isinstance(category, str):

        raise ValueError(
            "Unexpected inventory category data type."
        )

    if not category.strip():
        return []

    try:

        parsed = json.loads(category)

    except (ValueError, TypeError):

        return [category]

    if isinstance(parsed, list):

        if not all(
            isinstance(value, str)
            for value in parsed
        ):

            raise ValueError(
                "Inventory category array contains "
                "non-string values."
            )

        return parsed

    if isinstance(parsed, str):

        return [parsed] if parsed.strip() else []

    # Preserve legacy category names that happen to
    # resemble JSON numbers, booleans or null values.

    return [category]


# ============================================================
# INVENTORY JSON MIGRATION
# ============================================================

def migrate_inventory_categories_to_json(cursor):
    """
    Convert legacy inventory categories into JSON arrays.

    A temporary JSON column is used to avoid writing
    expanded JSON values into a limited VARCHAR column.

    The original column is retained until conversion
    and validation have completed.

    Safe to run again after successful conversion.
    """

    print("Checking inventory category data type...")

    cursor.execute("""
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'inventory'
          AND column_name = 'category'
    """, (
        DATABASE_NAME,
    ))

    column = cursor.fetchone()

    if column is None:

        raise RuntimeError(
            "Inventory category column not found."
        )

    column_type = column[0].lower()

    # ----------------------------------------
    # Skip completed JSON migration
    # ----------------------------------------

    if column_type == "json":

        print("Inventory category is already JSON")

        return

    # ----------------------------------------
    # Validate legacy column type
    # ----------------------------------------

    supported_legacy_types = {
        "varchar",
        "char",
        "enum",
        "text",
        "tinytext",
        "mediumtext",
        "longtext"
    }

    if column_type not in supported_legacy_types:

        raise RuntimeError(
            f"Unsupported inventory category type: "
            f"{column_type}"
        )

    print(
        f"Legacy inventory category type detected: "
        f"{column_type}"
    )

    # ----------------------------------------
    # Create temporary JSON column
    # ----------------------------------------

    if not column_exists(
        cursor,
        "inventory",
        "category_json_migration"
    ):

        cursor.execute("""
            ALTER TABLE inventory
            ADD COLUMN category_json_migration JSON NULL
        """)

        print("Created temporary JSON migration column")

    else:

        print(
            "Existing temporary JSON migration "
            "column detected"
        )

    # Verify the temporary column is compatible.

    cursor.execute("""
        SELECT data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'inventory'
          AND column_name = 'category_json_migration'
    """, (
        DATABASE_NAME,
    ))

    temporary_column = cursor.fetchone()

    if (
        temporary_column is None
        or temporary_column[0].lower() != "json"
        or temporary_column[1] != "YES"
    ):

        raise RuntimeError(
            "Temporary inventory migration column "
            "has an incompatible definition."
        )

    # ----------------------------------------
    # Read existing inventory records
    # ----------------------------------------

    cursor.execute("""
        SELECT id, category
        FROM inventory
    """)

    records = cursor.fetchall()

    converted_count = 0

    # ----------------------------------------
    # Convert categories into JSON arrays
    # ----------------------------------------

    for inventory_id, category in records:

        try:

            categories = normalize_inventory_categories(
                category
            )

        except ValueError as error:

            raise RuntimeError(
                f"Unable to migrate inventory item "
                f"{inventory_id}: {error}"
            ) from error

        cursor.execute("""
            UPDATE inventory
            SET category_json_migration = %s
            WHERE id = %s
        """, (
            json.dumps(
                categories,
                ensure_ascii=False
            ),
            inventory_id
        ))

        converted_count += 1

    # ----------------------------------------
    # Validate converted records
    # ----------------------------------------

    cursor.execute("""
        SELECT COUNT(*)
        FROM inventory
        WHERE category_json_migration IS NULL
           OR JSON_TYPE(category_json_migration) != 'ARRAY'
    """)

    invalid_records = cursor.fetchone()[0]

    if invalid_records > 0:

        raise RuntimeError(
            f"Inventory JSON migration validation failed. "
            f"{invalid_records} invalid records found."
        )

    # ----------------------------------------
    # Replace original category column
    # ----------------------------------------
    #
    # Both column changes occur in the same ALTER TABLE.
    #
    # MySQL DDL operations may implicitly commit.
    #
    # ----------------------------------------

    cursor.execute("""
        ALTER TABLE inventory
        DROP COLUMN category,
        CHANGE COLUMN category_json_migration
            category JSON NOT NULL
    """)

    print(
        f"Converted {converted_count} inventory "
        f"records to JSON categories"
    )

    print(
        "Inventory categories converted to JSON successfully"
    )


# ============================================================
# DATABASE STRUCTURE VALIDATION
# ============================================================

def validate_database_structure(cursor):
    """
    Verify that the required database tables and
    account relationship columns exist.

    This validation does not enforce initial seed counts,
    because administrators may customize seed records.
    """

    print("Validating database structure...")

    validate_selected_database(cursor)

    # ----------------------------------------
    # Existing application tables
    # ----------------------------------------

    existing_application_tables = {
        "event_types",
        "events",
        "donors",
        "donations",
        "volunteers",
        "attendees",
        "inventory",
        "inventory_categories",
        "event_inventory",
        "contribution_surveys"
    }

    # ----------------------------------------
    # Account management tables
    # ----------------------------------------

    account_management_tables = {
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
        "email_verification_tokens"
    }

    # ----------------------------------------
    # Technical database tables
    # ----------------------------------------

    technical_tables = {
        "schema_migrations"
    }

    required_tables = (
        existing_application_tables
        | account_management_tables
        | technical_tables
    )

    # ----------------------------------------
    # Retrieve existing database tables
    # ----------------------------------------

    cursor.execute("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = %s
          AND table_type = 'BASE TABLE'
    """, (
        DATABASE_NAME,
    ))

    actual_tables = {
        row[0] for row in cursor.fetchall()
    }

    missing_tables = (
        required_tables - actual_tables
    )

    if missing_tables:

        raise RuntimeError(
            "Missing required database tables: "
            + ", ".join(sorted(missing_tables))
        )

    print(
        f"Verified {len(required_tables)} "
        f"required database tables"
    )

    # ----------------------------------------
    # Validate account relationship columns
    # ----------------------------------------

    required_columns = {
        "event_inventory": {
            "id",
            "event_id",
            "inventory_id",
            "quantity_allocated",
            "quantity_distributed",
            "quantity_returned",
            "quantity_consumed"
        },
        "donors": {
            "fullname",
            "user_id"
        },
        "volunteers": {
            "fullname",
            "user_id"
        },
        "attendees": {
            "user_id",
            "name",
            "volunteer_interest",
            "first_shared_at"
        },
        "users": {
            "session_version"
        },
        "user_profiles": {
            "phone_verified_at"
        },
        "user_preferences": {
            "sms_notifications"
        },
        "user_contributor_roles": {
            "user_id",
            "contributor_role_id",
            "is_primary",
            "primary_user_id"
        },
        "permissions": {
            "contributor_assignable"
        },
        "account_applications": {
            "requested_role_id"
        },
        "password_reset_tokens": {
            "created_at",
            "expires_at",
            "used_at",
            "invalidated_at"
        },
        "email_verification_tokens": {
            "created_at",
            "expires_at",
            "used_at",
            "invalidated_at"
        },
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

        for column_name in columns:

            if not column_exists(
                cursor,
                table_name,
                column_name
            ):

                raise RuntimeError(
                    f"Missing required database column: "
                    f"{table_name}.{column_name}"
                )

    print("Required account columns verified")

    # ----------------------------------------
    # Validate account application structure
    # ----------------------------------------

    validate_application_role_structure(cursor)

    # ----------------------------------------
    # Verify application role migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        APPLICATION_ROLE_MIGRATION
    ):

        raise RuntimeError(
            "Required account application role "
            "migration has not been completed."
        )

    print("Account application role migration verified")


    # ----------------------------------------
    # Validate notification channel structure
    # ----------------------------------------

    validate_notification_channel_structure(cursor)

    # ----------------------------------------
    # Verify notification channel migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        NOTIFICATION_CHANNEL_MIGRATION
    ):

        raise RuntimeError(
            "Required notification channel "
            "migration has not been completed."
        )

    print("Notification channel migration verified")

    # ----------------------------------------
    # Validate token lifecycle structure
    # ----------------------------------------

    validate_token_lifecycle_structure(cursor)

    # ----------------------------------------
    # Verify token lifecycle migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        TOKEN_LIFECYCLE_MIGRATION
    ):

        raise RuntimeError(
            "Required token lifecycle "
            "migration has not been completed."
        )

    print("Token lifecycle migration verified")

    # ----------------------------------------
    # Validate notification delivery lifecycle
    # ----------------------------------------

    validate_notification_delivery_structure(cursor)

    # ----------------------------------------
    # Verify notification delivery migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        NOTIFICATION_DELIVERY_MIGRATION
    ):

        raise RuntimeError(
            "Required notification delivery lifecycle "
            "migration has not been completed."
        )

    print(
        "Notification delivery lifecycle migration verified"
    )

    # ----------------------------------------
    # Validate event inventory integrity
    # ----------------------------------------

    validate_event_inventory_structure(cursor)

    # ----------------------------------------
    # Verify event inventory integrity migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        EVENT_INVENTORY_MIGRATION
    ):

        raise RuntimeError(
            "Required event inventory integrity "
            "migration has not been completed."
        )

    print("Event inventory integrity migration verified")

    # ----------------------------------------
    # Validate donation precision migration
    # ----------------------------------------

    validate_donation_precision_structure(cursor)

    if not migration_exists(
        cursor,
        DONATION_PRECISION_MIGRATION
    ):

        raise RuntimeError(
            "Required donation precision migration "
            "has not been completed."
        )

    print("Donation precision migration verified")

    # Verify completion without re-enforcing customizable grants.
    if not migration_exists(cursor, PERSON_ACCESS_MIGRATION):
        raise RuntimeError(
            "Required person access permission migration "
            "has not been completed."
        )

    print("Person access permission migration verified")

    validate_attendee_profile_structure(cursor)
    if not migration_exists(cursor, ATTENDEE_PROFILE_MIGRATION):
        raise RuntimeError("Required attendee profile migration has not been completed.")
    print("Attendee profile migration verified")

    # Validate individual event subscription migration.

    validate_event_subscription_structure(cursor)

    if not migration_exists(
        cursor,
        EVENT_SUBSCRIPTION_MIGRATION
    ):
        raise RuntimeError(
            "Required event subscription migration "
            "has not been completed."
        )

    validate_support_availability_structure(cursor)

    if not migration_exists(cursor, SUPPORT_AVAILABILITY_MIGRATION):

        raise RuntimeError("Support availability migration is incomplete.")

    # Validate organization settings

    validate_organization_settings_structure(cursor)

    if not migration_exists(
        cursor,
        ORGANIZATION_SETTINGS_MIGRATION
    ):

        raise RuntimeError(
            "Organization settings migration is incomplete."
        )

    # ----------------------------------------
    # Validate inventory JSON column
    # ----------------------------------------

    cursor.execute("""
        SELECT data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'inventory'
          AND column_name = 'category'
    """, (
        DATABASE_NAME,
    ))

    category_column = cursor.fetchone()

    if (
        category_column is None
        or category_column[0].lower() != "json"
        or category_column[1] != "NO"
    ):

        raise RuntimeError(
            "Inventory category must be JSON NOT NULL."
        )

    print("Inventory JSON column verified")

    print("Database structure validation completed")


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

def setup_database():
    """
    Initialize the ACM database.

    Responsibilities:

    1. Create the database and missing tables.
    2. Initialize migration tracking.
    3. Run existing event migrations.
    4. Run existing inventory migrations.
    5. Convert legacy inventory categories to JSON.
    6. Run account management migrations.
    7. Run donation precision migration.
    8. Initialize account seed data once.
    9. Apply baseline person access permission migration.
    10. Apply attendee profile field migration.
    11. Validate the resulting database structure.

    Initial administrator creation is handled separately.
    """

    conn = None
    cursor = None

    lock_acquired = False

    try:

        print()
        print("=" * 60)
        print("ACM DASHBOARD - DATABASE SETUP")
        print("=" * 60)
        print()

        validate_setup_environment()

        environment = (
            "TESTING"
            if is_test_mode()
            else "LIVE"
        )

        print(f"Environment: {environment}")
        print(f"Target database: {DATABASE_NAME}")
        print()    

        # ----------------------------------------
        # Connect to MySQL
        # ----------------------------------------

        print("Connecting to MySQL...")

        connection_config = DATABASE_CONFIG.copy()

        # Connect without selecting a database because
        # the target database may not exist yet.

        connection_config.pop("database")

        conn = mysql.connector.connect(
            **connection_config,
            charset="utf8mb4",
            autocommit=False,
            connection_timeout=10
        )

        cursor = conn.cursor()

        # Use UTC for database-generated timestamps.

        cursor.execute("""
            SET SESSION time_zone = '+00:00'
        """)

        print("Connected to MySQL successfully")

        # ----------------------------------------
        # Prevent concurrent database setup
        # ----------------------------------------

        acquire_migration_lock(
            cursor,
            DATABASE_SETUP_LOCK,
            timeout=60
        )

        lock_acquired = True

        print("Database setup lock acquired")

        # ----------------------------------------
        # STEP 1: Create database and tables
        # ----------------------------------------

        print()
        print("[1/14] Creating database tables...")
        print("-" * 60)

        # Verify the environment before creating
        # or selecting the target database.

        validate_setup_environment()

        cursor.execute(f"""
            CREATE DATABASE IF NOT EXISTS
                `{DATABASE_NAME}`
            CHARACTER SET utf8mb4
            COLLATE utf8mb4_0900_ai_ci
        """)

        cursor.execute(
            f"USE `{DATABASE_NAME}`"
        )

        validate_selected_database(cursor)

        run_sql_file(
            cursor,
            "schema.sql"
        )

        validate_selected_database(cursor)

        conn.commit()

        print("Database tables initialized")

        # ----------------------------------------
        # STEP 2: Initialize migration tracking
        # ----------------------------------------

        print()
        print("[2/14] Initializing migration tracking...")
        print("-" * 60)

        create_migration_tracking_table(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # STEP 3: Update events table
        # ----------------------------------------

        print()
        print("[3/14] Checking event migrations...")
        print("-" * 60)

        update_events_table(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # STEP 4: Update inventory tables
        # ----------------------------------------

        print()
        print("[4/14] Checking inventory migrations...")
        print("-" * 60)

        update_inventory_tables(
            cursor
        )

        update_event_inventory_integrity(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # STEP 5: Convert inventory categories
        # ----------------------------------------

        print()
        print("[5/14] Checking inventory JSON migration...")
        print("-" * 60)

        migrate_inventory_categories_to_json(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # STEP 6: Update account tables
        # ----------------------------------------

        print()
        print("[6/14] Checking account migrations...")
        print("-" * 60)

        update_account_tables(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # STEP 7: Update donation precision
        # ----------------------------------------

        print()
        print("[7/14] Checking donation precision migration...")
        print("-" * 60)

        update_donation_precision(cursor)

        conn.commit()

        # ----------------------------------------
        # STEP 8: Initialize account seed data
        # ----------------------------------------

        print()
        print("[8/14] Checking account seed data...")
        print("-" * 60)

        # The seed function manages its own transaction.
        #
        # All previous database changes must be committed
        # before calling this function.

        seed_account_tables(
            conn,
            cursor
        )

        # ----------------------------------------
        # STEP 9: Apply person access permission migration
        # ----------------------------------------

        print()
        print("[9/14] Checking person access permission migration...")
        print("-" * 60)

        update_person_access_permissions(cursor)

        conn.commit()

        # ----------------------------------------
        # STEP 10: Apply attendee profile field migration
        # ----------------------------------------

        print()
        print("[10/14] Checking attendee profile migration...")
        print("-" * 60)

        update_attendee_profile_fields(cursor)

        conn.commit()

        # ----------------------------------------
        # STEP 11: Apply individual event subscription migration
        # ----------------------------------------

        print()
        print("[11/14] Checking individual event subscription migration...")
        print("-" * 60)

        update_event_subscriptions(cursor)

        conn.commit()

        # STEP 12: Apply organization settings migration

        print()
        print("[12/14] Checking organization settings migration...")

        update_organization_settings(cursor)

        conn.commit()

        # ----------------------------------------
        # STEP 13: Apply support availability migration

        print()
        print("[13/14] Checking support availability migration...")

        update_support_availability(cursor)

        conn.commit()

        # STEP 14: Validate database structure
        # ----------------------------------------

        print()
        print("[14/14] Validating database structure...")
        print("-" * 60)

        validate_database_structure(
            cursor
        )

        conn.commit()

        # ----------------------------------------
        # Database setup completed
        # ----------------------------------------

        print()
        print("=" * 60)
        print("DATABASE SETUP COMPLETED SUCCESSFULLY")
        print("=" * 60)
        print(f"Environment: {environment}")
        print(f"Database: {DATABASE_NAME}")
        print()

    except Exception as error:

        if conn is not None and conn.is_connected():

            conn.rollback()

        print()
        print("=" * 60)
        print("DATABASE SETUP FAILED")
        print("=" * 60)

        print(f"Error: {error}")

        print(
            "Uncommitted database changes were rolled back."
        )

        print(
            "Previously committed changes and MySQL DDL "
            "operations may remain applied."
        )

        print()

        raise

    finally:

        # ----------------------------------------
        # Release database setup lock
        # ----------------------------------------

        if (
            lock_acquired
            and cursor is not None
            and conn is not None
            and conn.is_connected()
        ):

            try:

                release_migration_lock(
                    cursor,
                    DATABASE_SETUP_LOCK
                )

                print("Database setup lock released")

            except Exception as lock_error:

                print(
                    f"Warning: Unable to release setup "
                    f"lock explicitly: {lock_error}"
                )

        # ----------------------------------------
        # Close database resources
        # ----------------------------------------

        try:

            if cursor is not None:

                cursor.close()

        finally:

            if conn is not None:

                conn.close()

                print("Database connection closed")


# ============================================================
# MAIN EXECUTION
# ============================================================

if __name__ == "__main__":
    setup_database()