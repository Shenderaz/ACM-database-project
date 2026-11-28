
from pathlib import Path


# ============================================================
# DATABASE CONFIGURATION
# ============================================================

DATABASE_NAME = "acm_database"

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = BASE_DIR / "schema"

ACCOUNT_SEED_MIGRATION = "003_initial_account_seed"
INITIAL_ADMIN_MIGRATION = "004_initial_admin_created"

ACCOUNT_SEED_LOCK = "acm_database.account_seed"


# ============================================================
# GENERAL DATABASE MIGRATION HELPERS
# ============================================================

def column_exists(cursor, table_name, column_name):
    """
    Check whether a column exists in the specified table.
    """

    cursor.execute("""
        SELECT COUNT(*)
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = %s
    """, (
        DATABASE_NAME,
        table_name,
        column_name
    ))

    return cursor.fetchone()[0] > 0


def foreign_key_exists(
    cursor,
    table_name,
    column_name,
    referenced_table,
    referenced_column="id",
    delete_rule="SET NULL"
):
    """
    Check whether the required foreign key relationship exists.

    If the column already has an incompatible foreign key,
    stop the migration instead of silently replacing it.
    """

    cursor.execute("""
        SELECT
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
          AND kcu.table_name = %s
          AND kcu.column_name = %s
          AND kcu.referenced_table_name IS NOT NULL
    """, (
        DATABASE_NAME,
        table_name,
        column_name
    ))

    relationships = cursor.fetchall()

    if not relationships:
        return False

    expected_relationship = (
        DATABASE_NAME,
        referenced_table,
        referenced_column,
        delete_rule
    )

    for relationship in relationships:
        if tuple(relationship) != expected_relationship:
            raise RuntimeError(
                f"Incompatible foreign key found on "
                f"{table_name}.{column_name}"
            )

    return True


def get_existing_columns(cursor, table_name):
    """
    Retrieve the names of all columns in a table.
    """

    cursor.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
    """, (
        DATABASE_NAME,
        table_name
    ))

    return {
        row[0] for row in cursor.fetchall()
    }


def add_missing_columns(
    cursor,
    table_name,
    required_columns
):
    """
    Add missing columns without modifying existing columns.

    Table names and column definitions must originate from
    trusted migration code, never from user input.
    """

    existing_columns = get_existing_columns(
        cursor,
        table_name
    )

    for column_name, column_definition in required_columns.items():

        if column_name not in existing_columns:

            cursor.execute(
                f"ALTER TABLE `{DATABASE_NAME}`.`{table_name}` "
                f"ADD COLUMN `{column_name}` {column_definition}"
            )

            print(
                f"Added missing column: "
                f"{table_name}.{column_name}"
            )

        else:

            print(
                f"Column already exists: "
                f"{table_name}.{column_name}"
            )


# ============================================================
# EVENT TABLE MIGRATIONS
# ============================================================

def update_events_table(cursor):

    # Columns expected by the Event model

    required_columns = {
        "event_budget": (
            "DECIMAL(10,2) NOT NULL DEFAULT 0.00"
        ),
        "volunteers_needed": (
            "INT NOT NULL DEFAULT 0"
        ),
        "volunteer_hours": (
            "INT NOT NULL DEFAULT 0"
        ),
        "impact": (
            "TEXT NULL"
        ),
        "money_donated": (
            "DECIMAL(10,2) NOT NULL DEFAULT 0.00"
        ),
        "current_budget": (
            "DECIMAL(10,2) NOT NULL DEFAULT 0.00"
        ),
        "current_costs": (
            "DECIMAL(10,2) NOT NULL DEFAULT 0.00"
        ),
        "total_donation_count": (
            "INT NOT NULL DEFAULT 0"
        ),
        "dietary_restrictions": (
            "TEXT NULL"
        ),
        "food_preferences": (
            "TEXT NULL"
        )
    }

    add_missing_columns(
        cursor,
        "events",
        required_columns
    )

    print("Events table updates completed")


# ============================================================
# INVENTORY TABLE MIGRATIONS
# ============================================================

def update_inventory_tables(cursor):

    # ----------------------------------------
    # Inventory table
    # ----------------------------------------

    required_inventory_columns = {
        "inventory_type": (
            "ENUM('donated', 'general') "
            "NOT NULL DEFAULT 'donated'"
        ),
        "stock_type": (
            "ENUM('reusable', 'consumable') NULL"
        )
    }

    add_missing_columns(
        cursor,
        "inventory",
        required_inventory_columns
    )

    # ----------------------------------------
    # Preserve JSON inventory categories
    # ----------------------------------------
    #
    # Inventory categories support multiple values.
    #
    # Do not convert JSON columns back to VARCHAR.
    #
    # Older category columns will be converted by
    # the existing JSON migration function.
    #
    # ----------------------------------------

    cursor.execute("""
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = %s
    """, (
        DATABASE_NAME,
        "inventory",
        "category"
    ))

    category_column = cursor.fetchone()

    if category_column is None:

        raise RuntimeError(
            "Inventory category column was not found."
        )

    category_data_type = category_column[0].lower()

    if category_data_type == "json":

        print(
            "Inventory category already supports JSON"
        )

    else:

        print(
            "Legacy inventory category column detected. "
            "JSON migration is required."
        )

    # ----------------------------------------
    # Make date_received optional
    # ----------------------------------------

    cursor.execute("""
        SELECT is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = %s
    """, (
        DATABASE_NAME,
        "inventory",
        "date_received"
    ))

    date_column = cursor.fetchone()

    if date_column is None:

        raise RuntimeError(
            "Inventory date_received column was not found."
        )

    if date_column[0] == "NO":

        cursor.execute("""
            ALTER TABLE `acm_database`.`inventory`
            MODIFY COLUMN date_received DATE NULL
        """)

        print(
            "Updated inventory.date_received to allow NULL"
        )

    else:

        print(
            "Inventory date_received already allows NULL"
        )

    # ----------------------------------------
    # Inventory categories table
    # ----------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS
        `acm_database`.`inventory_categories` (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL UNIQUE
        )
    """)

    categories = [
        "Clothing",
        "Books & Media",
        "Food",
        "Household",
        "Toys & Games",
        "Kitchen Supplies",
        "Tools & Equipment",
        "Cleaning Supplies",
        "Other"
    ]

    cursor.executemany("""
        INSERT IGNORE INTO
        `acm_database`.`inventory_categories` (name)
        VALUES (%s)
    """, [
        (category,) for category in categories
    ])

    print("Inventory categories table is ready")

    # ----------------------------------------
    # Event inventory table
    # ----------------------------------------

    required_event_inventory_columns = {
        "quantity_returned": (
            "INT NOT NULL DEFAULT 0 "
            "CHECK (quantity_returned >= 0)"
        ),
        "quantity_consumed": (
            "INT NOT NULL DEFAULT 0 "
            "CHECK (quantity_consumed >= 0)"
        )
    }

    add_missing_columns(
        cursor,
        "event_inventory",
        required_event_inventory_columns
    )

    print("Inventory table updates completed")


# ============================================================
# DATABASE MIGRATION TRACKING
# ============================================================

def create_migration_tracking_table(cursor):
    """
    Create the table used to track completed migrations.

    Migration records must not be removed during normal
    database initialization.
    """

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS
        `acm_database`.`schema_migrations` (
            id INT AUTO_INCREMENT PRIMARY KEY,

            migration_name VARCHAR(150)
                NOT NULL UNIQUE,

            applied_at DATETIME
                NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
    """)

    print("Database migration tracking table is ready")


def migration_exists(cursor, migration_name):
    """
    Determine whether a named migration has been completed.
    """

    cursor.execute("""
        SELECT COUNT(*)
        FROM `acm_database`.`schema_migrations`
        WHERE migration_name = %s
    """, (
        migration_name,
    ))

    return cursor.fetchone()[0] > 0


def record_migration(cursor, migration_name):
    """
    Record a successfully completed migration.

    Transaction commits are handled by the calling function.
    """

    cursor.execute("""
        INSERT INTO `acm_database`.`schema_migrations` (
            migration_name
        )
        VALUES (%s)
    """, (
        migration_name,
    ))

    print(f"Recorded migration: {migration_name}")


# ============================================================
# EXISTING PERSON TABLE ACCOUNT RELATIONSHIPS
# ============================================================

def add_user_relationship(
    cursor,
    table_name,
    constraint_name
):
    """
    Add an optional user account relationship to an
    existing person table.

    Existing records remain valid without a user account.
    """

    allowed_tables = {
        "donors": "fk_donors_user",
        "volunteers": "fk_volunteers_user",
        "attendees": "fk_attendees_user"
    }

    if allowed_tables.get(table_name) != constraint_name:

        raise ValueError(
            "Invalid account relationship migration."
        )

    # ----------------------------------------
    # Add user_id column
    # ----------------------------------------

    if not column_exists(
        cursor,
        table_name,
        "user_id"
    ):

        cursor.execute(
            f"ALTER TABLE `{DATABASE_NAME}`.`{table_name}` "
            f"ADD COLUMN `user_id` INT NULL"
        )

        print(
            f"Added account relationship column: "
            f"{table_name}.user_id"
        )

    else:

        print(
            f"Account relationship column already exists: "
            f"{table_name}.user_id"
        )

    # ----------------------------------------
    # Verify column compatibility
    # ----------------------------------------

    cursor.execute("""
        SELECT column_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = 'user_id'
    """, (
        DATABASE_NAME,
        table_name
    ))

    column_type, is_nullable = cursor.fetchone()

    if (
        column_type.lower() not in ("int", "int(11)")
        or is_nullable != "YES"
    ):

        raise RuntimeError(
            f"{table_name}.user_id must be a nullable "
            f"signed INT column."
        )

    # ----------------------------------------
    # Add user account foreign key
    # ----------------------------------------

    if not foreign_key_exists(
        cursor,
        table_name,
        "user_id",
        "users",
        "id",
        "SET NULL"
    ):

        cursor.execute(
            f"ALTER TABLE `{DATABASE_NAME}`.`{table_name}` "
            f"ADD CONSTRAINT `{constraint_name}` "
            f"FOREIGN KEY (`user_id`) "
            f"REFERENCES `{DATABASE_NAME}`.`users` (`id`) "
            f"ON DELETE SET NULL"
        )

        print(
            f"Added account foreign key: "
            f"{constraint_name}"
        )

    else:

        print(
            f"Account foreign key already exists: "
            f"{table_name}.user_id"
        )


# ============================================================
# DONOR TABLE MIGRATIONS
# ============================================================

def update_donors_table(cursor):

    add_user_relationship(
        cursor,
        "donors",
        "fk_donors_user"
    )

    print("Donors table updates completed")


# ============================================================
# VOLUNTEER TABLE MIGRATIONS
# ============================================================

def update_volunteers_table(cursor):

    add_user_relationship(
        cursor,
        "volunteers",
        "fk_volunteers_user"
    )

    print("Volunteers table updates completed")


# ============================================================
# ATTENDEE TABLE MIGRATIONS
# ============================================================

def update_attendees_table(cursor):

    add_user_relationship(
        cursor,
        "attendees",
        "fk_attendees_user"
    )

    print("Attendees table updates completed")


# ============================================================
# USER ACCOUNT TABLE MIGRATIONS
# ============================================================

def update_users_table(cursor):

    # ----------------------------------------
    # Session version
    # ----------------------------------------
    #
    # Incrementing session_version invalidates
    # previously issued login sessions when the
    # authentication backend checks the version.
    #
    # ----------------------------------------

    required_user_columns = {
        "session_version": (
            "INT UNSIGNED NOT NULL DEFAULT 1"
        )
    }

    add_missing_columns(
        cursor,
        "users",
        required_user_columns
    )

    cursor.execute("""
        SELECT column_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'users'
          AND column_name = 'session_version'
    """, (
        DATABASE_NAME,
    ))

    column_type, is_nullable, column_default = (
        cursor.fetchone()
    )

    if (
        column_type.lower() not in (
            "int unsigned",
            "int(10) unsigned"
        )
        or is_nullable != "NO"
        or str(column_default) != "1"
    ):

        raise RuntimeError(
            "users.session_version has an incompatible "
            "column definition."
        )

    print("Users table updates completed")


# ============================================================
# ACCOUNT TABLE MIGRATION COORDINATOR
# ============================================================

def update_account_tables(cursor):
    """
    Run account-related schema migrations.

    Each migration checks the existing database structure
    before attempting to modify it.
    """

    print("Checking account table migrations...")

    # ----------------------------------------
    # Existing person table relationships
    # ----------------------------------------

    update_donors_table(cursor)
    update_volunteers_table(cursor)
    update_attendees_table(cursor)

    relationship_migration = (
        "001_account_relationships"
    )

    if not migration_exists(
        cursor,
        relationship_migration
    ):

        record_migration(
            cursor,
            relationship_migration
        )

    # ----------------------------------------
    # User session version
    # ----------------------------------------

    update_users_table(cursor)

    session_migration = (
        "002_account_session_version"
    )

    if not migration_exists(
        cursor,
        session_migration
    ):

        record_migration(
            cursor,
            session_migration
        )

    print("Account table migrations completed")


# ============================================================
# DATABASE MIGRATION LOCKS
# ============================================================

def acquire_migration_lock(
    cursor,
    lock_name,
    timeout=30
):
    """
    Acquire a MySQL advisory lock.

    Prevents multiple cooperating processes from running
    the same protected operation simultaneously.
    """

    cursor.execute("""
        SELECT GET_LOCK(%s, %s)
    """, (
        lock_name,
        timeout
    ))

    result = cursor.fetchone()[0]

    if result != 1:

        raise RuntimeError(
            f"Unable to acquire migration lock: "
            f"{lock_name}"
        )


def release_migration_lock(cursor, lock_name):
    """
    Release a previously acquired MySQL advisory lock.
    """

    cursor.execute("""
        SELECT RELEASE_LOCK(%s)
    """, (
        lock_name,
    ))

    result = cursor.fetchone()[0]

    if result != 1:

        print(
            f"Warning: Migration lock was not released "
            f"normally: {lock_name}"
        )


# ============================================================
# ACCOUNT SEED DATA VALIDATION
# ============================================================

def validate_account_seed_data(cursor):
    """
    Validate initial seed record counts.

    This function is intended for the initial seed migration,
    before administrators customize the records.
    """

    expected_records = {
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

    for table_name, expected_count in expected_records.items():

        cursor.execute(
            f"SELECT COUNT(*) "
            f"FROM `{DATABASE_NAME}`.`{table_name}`"
        )

        actual_count = cursor.fetchone()[0]

        if actual_count != expected_count:

            raise RuntimeError(
                f"Account seed validation failed for "
                f"{table_name}. "
                f"Expected {expected_count} records, "
                f"found {actual_count}."
            )

        print(
            f"Validated {table_name}: "
            f"{actual_count} records"
        )


# ============================================================
# ACCOUNT SEED TRANSACTION SUPPORT
# ============================================================

def validate_seed_storage_engines(cursor):
    """
    Ensure all tables involved in account seeding use InnoDB.

    Transactional storage is required so failed seed inserts
    and their migration record can be rolled back together.
    """

    required_tables = {
        "roles",
        "permissions",
        "role_permissions",
        "contributor_categories",
        "contributor_roles",
        "contributor_role_categories",
        "contributor_role_permissions",
        "user_contributor_roles",
        "user_permissions",
        "schema_migrations"
    }

    cursor.execute("""
        SELECT table_name, engine
        FROM information_schema.tables
        WHERE table_schema = %s
    """, (
        DATABASE_NAME,
    ))

    existing_tables = {
        table_name: engine
        for table_name, engine in cursor.fetchall()
    }

    for table_name in required_tables:

        engine = existing_tables.get(table_name)

        if engine is None or engine.upper() != "INNODB":

            raise RuntimeError(
                f"Account seed table {table_name} "
                f"must exist and use InnoDB."
            )


# ============================================================
# INITIAL ACCOUNT SEED MIGRATION
# ============================================================

def seed_account_tables(connection, cursor):
    """
    Execute account_seed.sql once.

    Seed inserts and the completed migration record are
    committed within the same transaction.

    Existing administrator customizations are preserved
    because completed seed migrations are skipped.

    The caller must commit earlier schema migrations
    before invoking this function.
    """

    if connection.in_transaction:

        raise RuntimeError(
            "Commit existing database changes before "
            "running the account seed migration."
        )

    lock_acquired = False

    try:

        # ----------------------------------------
        # Prevent concurrent seed execution
        # ----------------------------------------

        acquire_migration_lock(
            cursor,
            ACCOUNT_SEED_LOCK
        )

        lock_acquired = True

        # ----------------------------------------
        # Check whether seed migration is complete
        # ----------------------------------------

        if migration_exists(
            cursor,
            ACCOUNT_SEED_MIGRATION
        ):

            connection.rollback()

            print(
                "Account seed migration already completed. "
                "Existing account records preserved."
            )

            return False

        # ----------------------------------------
        # Validate transactional storage
        # ----------------------------------------

        validate_seed_storage_engines(cursor)

        # End the read-only transaction before starting
        # the dedicated seed transaction.

        connection.rollback()

        # ----------------------------------------
        # Locate account seed SQL file
        # ----------------------------------------

        seed_file = SCHEMA_DIR / "account_seed.sql"

        if not seed_file.is_file():

            raise FileNotFoundError(
                f"Account seed file not found: {seed_file}"
            )

        sql = seed_file.read_text(
            encoding="utf-8"
        )

        if not sql.strip():

            raise RuntimeError(
                "account_seed.sql is empty."
            )

        # ----------------------------------------
        # Start account seed transaction
        # ----------------------------------------

        connection.start_transaction()

        print("Initializing account seed data...")

        # account_seed.sql contains USE and INSERT
        # statements only. Do not add DDL or COMMIT
        # statements to this seed file.

        cursor.execute(sql)

        # Consume remaining SQL statement results.
        # Errors from subsequent statements must propagate.

        while cursor.nextset():
            pass

        # ----------------------------------------
        # Validate seed records
        # ----------------------------------------

        validate_account_seed_data(cursor)

        # ----------------------------------------
        # Record completed migration
        # ----------------------------------------

        record_migration(
            cursor,
            ACCOUNT_SEED_MIGRATION
        )

        # ----------------------------------------
        # Commit seed records and migration together
        # ----------------------------------------

        connection.commit()

        print(
            "Account seed migration completed successfully"
        )

        return True

    except Exception:

        connection.rollback()

        print(
            "Account seed migration failed. "
            "Uncommitted seed changes were rolled back."
        )

        raise

    finally:

        if lock_acquired:

            release_migration_lock(
                cursor,
                ACCOUNT_SEED_LOCK
            )


# ============================================================
# INITIAL ADMINISTRATOR CREATION TRACKING
# ============================================================

def initial_admin_created(cursor):
    """
    Check whether the initial administrator has already
    been created.

    This remains true even if the original administrator
    account is subsequently removed.
    """

    return migration_exists(
        cursor,
        INITIAL_ADMIN_MIGRATION
    )


def administrator_exists(cursor):
    """
    Check whether any account has the Admin authorization
    role, regardless of its current account status.
    """

    cursor.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM `acm_database`.`user_roles` ur
            JOIN `acm_database`.`roles` r
              ON r.id = ur.role_id
            WHERE r.name = 'Admin'
        )
    """)

    return bool(cursor.fetchone()[0])


def record_initial_admin_creation(cursor):
    """
    Permanently record initial administrator creation.

    This function must only be called by the dedicated
    administrator creation script.

    The administrator account, profile, preferences,
    role assignment, audit record and initialization
    record must be committed in the same transaction.

    The administrator creation script must also acquire
    an advisory lock before checking or creating the
    initial administrator.
    """

    record_migration(
        cursor,
        INITIAL_ADMIN_MIGRATION
    )


# ============================================================
# END OF DATABASE MIGRATION FUNCTIONS
# ============================================================

