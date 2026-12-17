import re
from pathlib import Path

from Database.database import (
    get_database_config,
    is_test_mode,
    LIVE_DATABASE_NAME,
    TEST_DATABASE_NAME
)

# ============================================================
# DATABASE CONFIGURATION
# ============================================================

DATABASE_CONFIG = get_database_config()

DATABASE_NAME = DATABASE_CONFIG["database"]

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = BASE_DIR / "schema"

ACCOUNT_SEED_MIGRATION = "003_initial_account_seed"
INITIAL_ADMIN_MIGRATION = "004_initial_admin_created"
APPLICATION_ROLE_MIGRATION = "005_application_requested_role"
NOTIFICATION_CHANNEL_MIGRATION = "006_notification_channels"
TOKEN_LIFECYCLE_MIGRATION = "007_token_lifecycle"
NOTIFICATION_DELIVERY_MIGRATION = (
    "008_notification_delivery_lifecycle"
)

EVENT_INVENTORY_MIGRATION = "009_event_inventory_integrity"
DONATION_PRECISION_MIGRATION = "010_donation_precision"
PERSON_ACCESS_MIGRATION = "011_person_access_permissions"
ATTENDEE_PROFILE_MIGRATION = "012_attendee_profile_fields"
EVENT_SUBSCRIPTION_MIGRATION = "013_individual_event_subscriptions"

ACCOUNT_SEED_LOCK = (
    f"{DATABASE_NAME}.account_seed"
)


# ============================================================
# GENERAL DATABASE MIGRATION HELPERS
# ============================================================

def validate_migration_database(cursor):
    """
    Ensure migration operations target the configured
    database environment.
    """

    current_config = get_database_config()

    if current_config != DATABASE_CONFIG:

        raise RuntimeError(
            "Database configuration changed after "
            "migration initialization."
        )

    expected_database = (
        TEST_DATABASE_NAME
        if is_test_mode()
        else LIVE_DATABASE_NAME
    )

    if DATABASE_NAME != expected_database:

        raise RuntimeError(
            "Invalid migration database environment."
        )

    cursor.execute("SELECT DATABASE()")

    selected_database = cursor.fetchone()[0]

    if selected_database != DATABASE_NAME:

        raise RuntimeError(
            f"Migration database mismatch. "
            f"Expected: {DATABASE_NAME}. "
            f"Selected: {selected_database}."
        )

def column_exists(cursor, table_name, column_name):
    """
    Check whether a column exists in the specified table.
    """

    validate_migration_database(cursor)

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

    validate_migration_database(cursor)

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

    validate_migration_database(cursor)    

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

    validate_migration_database(cursor)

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

def normalize_check_clause(clause):
    """
    Normalize supported token CHECK expressions while
    preserving logical grouping and operator precedence.

    Supports:
        - Column identifiers
        - IS NULL
        - IS NOT NULL
        - Comparison operators
        - AND
        - OR
        - Parenthesized expressions

    Unsupported expressions are rejected rather than
    incorrectly identified as equivalent.
    """

    if not isinstance(clause, str) or not clause.strip():

        raise ValueError(
            "CHECK constraint expression is required."
        )

    # ----------------------------------------
    # Tokenize the expression
    # ----------------------------------------

    token_pattern = re.compile(
        r"\s+"
        r"|`[A-Za-z_][A-Za-z0-9_]*`"
        r"|[A-Za-z_][A-Za-z0-9_]*"
        r"|>=|<=|<>|!="
        r"|[()=<>]"
    )

    tokens = []
    position = 0

    while position < len(clause):

        match = token_pattern.match(
            clause,
            position
        )

        if match is None:

            raise ValueError(
                "Unsupported CHECK constraint expression."
            )

        token = match.group()

        if not token.isspace():

            tokens.append(
                token.strip("`").lower()
            )

        position = match.end()

    # ----------------------------------------
    # Parser state
    # ----------------------------------------

    position = 0

    allowed_columns = {
        "created_at",
        "expires_at",
        "used_at",
        "invalidated_at"
    }

    def peek():

        if position >= len(tokens):
            return None

        return tokens[position]

    def consume(expected=None):

        nonlocal position

        token = peek()

        if token is None:

            raise ValueError(
                "Unexpected end of CHECK expression."
            )

        if expected is not None and token != expected:

            raise ValueError(
                f"Expected '{expected}' in CHECK expression."
            )

        position += 1

        return token

    # ----------------------------------------
    # Parse column identifiers
    # ----------------------------------------

    def parse_column():

        column = consume()

        if column not in allowed_columns:

            raise ValueError(
                "Unsupported CHECK constraint column."
            )

        return column

    # ----------------------------------------
    # Parse individual predicates
    # ----------------------------------------

    def parse_predicate():

        left = parse_column()

        operator = consume()

        if operator == "is":

            if peek() == "not":

                consume("not")
                consume("null")

                return (
                    "is_not_null",
                    left
                )

            consume("null")

            return (
                "is_null",
                left
            )

        if operator not in (
            "=",
            "!=",
            "<>",
            ">",
            "<",
            ">=",
            "<="
        ):

            raise ValueError(
                "Unsupported CHECK comparison operator."
            )

        right = parse_column()

        return (
            "comparison",
            operator,
            left,
            right
        )

    # ----------------------------------------
    # Parse grouped expressions
    # ----------------------------------------

    def parse_primary():

        if peek() == "(":

            consume("(")

            expression = parse_or()

            consume(")")

            return expression

        return parse_predicate()

    # ----------------------------------------
    # AND has higher precedence than OR
    # ----------------------------------------

    def parse_and():

        expression = parse_primary()

        while peek() == "and":

            consume("and")

            expression = (
                "and",
                expression,
                parse_primary()
            )

        return expression

    # ----------------------------------------
    # Parse OR expressions
    # ----------------------------------------

    def parse_or():

        expression = parse_and()

        while peek() == "or":

            consume("or")

            expression = (
                "or",
                expression,
                parse_and()
            )

        return expression

    # ----------------------------------------
    # Parse the complete expression
    # ----------------------------------------

    result = parse_or()

    if position != len(tokens):

        raise ValueError(
            "Unexpected tokens in CHECK expression."
        )

    return result

def normalize_notification_check_clause(clause):
    """
    Normalize notification CHECK expressions.

    Preserve logical grouping, literal values and
    comparison operators while accommodating MySQL's
    metadata formatting.

    Unsupported expressions require manual review.
    """

    if not isinstance(clause, str) or not clause.strip():

        raise ValueError(
            "CHECK constraint expression is required."
        )

    # ----------------------------------------
    # Tokenize the expression
    # ----------------------------------------

    token_pattern = re.compile(
        r"\s+"
        r"|`[A-Za-z_][A-Za-z0-9_]*`"
        r"|(?:_utf8mb4|_utf8mb3|_ascii|_latin1)"
        r"\\'(?:Pending|Processing|Sent|Failed|Cancelled)\\'"
        r"|'(?:[^']|'')*'"
        r"|[A-Za-z_][A-Za-z0-9_]*"
        r"|[0-9]+"
        r"|>=|<=|<>|!="
        r"|[(),=<>]"
    )

    tokens = []
    position = 0

    while position < len(clause):

        match = token_pattern.match(
            clause,
            position
        )

        if match is None:

            raise ValueError(
                "Unsupported notification CHECK expression."
            )

        token = match.group()
        position = match.end()

        if token.isspace():
            continue

        # ----------------------------------------
        # Normalize escaped ENUM literals
        # ----------------------------------------
        #
        # MySQL CHECK metadata may contain escaped
        # quotation marks around ENUM string values.
        #
        # Normalize only recognized delivery statuses
        # with supported character-set introducers.
        #
        # ----------------------------------------

        if re.fullmatch(
            r"(?:_utf8mb4|_utf8mb3|_ascii|_latin1)"
            r"\\'(Pending|Processing|Sent|Failed|Cancelled)\\'",
            token
        ):

            tokens.append(
                "'" + token.split("\\'")[1] + "'"
            )

            continue

        # Preserve case-sensitive string literal values.

        if token.startswith("'"):

            tokens.append(token)
            continue

        token = token.strip("`").lower()

        # MySQL may represent Boolean values numerically.

        if token == "true":
            token = "1"

        elif token == "false":
            token = "0"

        elif token == "!=":
            token = "<>"

        tokens.append(token)

    # MySQL may include character-set introducers
    # before string literals in CHECK metadata.

    normalized_tokens = []

    for index, token in enumerate(tokens):

        if (
            token in (
                "_utf8mb4",
                "_utf8mb3",
                "_ascii",
                "_latin1"
            )
            and index + 1 < len(tokens)
            and tokens[index + 1].startswith("'")
        ):
            continue

        normalized_tokens.append(token)

    tokens = normalized_tokens
    position = 0

    allowed_columns = {
        "in_app_visible",
        "is_read",
        "created_at",
        "read_at",
        "delivery_status",
        "attempt_count",
        "last_attempt_at",
        "next_attempt_at",
        "sent_at",
        "cancelled_at",
        "processing_started_at",
        "claim_token"
    }

    def peek():

        if position >= len(tokens):
            return None

        return tokens[position]

    def consume(expected=None):

        nonlocal position

        token = peek()

        if token is None:

            raise ValueError(
                "Unexpected end of CHECK expression."
            )

        if expected is not None and token != expected:

            raise ValueError(
                f"Expected '{expected}' in CHECK expression."
            )

        position += 1

        return token

    def parse_operand():

        token = consume()

        if token in allowed_columns:

            return (
                "column",
                token
            )

        if token.isdigit():

            return (
                "number",
                int(token)
            )

        if token.startswith("'"):

            return (
                "string",
                token
            )

        if token in (
            "char_length",
            "character_length"
        ):

            consume("(")

            column = consume()

            if column != "claim_token":

                raise ValueError(
                    "Unsupported CHAR_LENGTH argument."
                )

            consume(")")

            return (
                "char_length",
                column
            )

        raise ValueError(
            "Unsupported notification CHECK operand."
        )

    def parse_predicate():

        left = parse_operand()
        operator = consume()

        if operator == "is":

            if peek() == "not":

                consume("not")
                consume("null")

                return (
                    "is_not_null",
                    left
                )

            consume("null")

            return (
                "is_null",
                left
            )

        if operator == "in":

            consume("(")

            values = [
                parse_operand()
            ]

            while peek() == ",":

                consume(",")

                values.append(
                    parse_operand()
                )

            consume(")")

            return (
                "in",
                left,
                tuple(values)
            )

        if operator not in (
            "=",
            "<>",
            ">",
            "<",
            ">=",
            "<="
        ):

            raise ValueError(
                "Unsupported CHECK comparison operator."
            )

        return (
            "comparison",
            operator,
            left,
            parse_operand()
        )

    def parse_primary():

        if peek() == "(":

            consume("(")

            expression = parse_or()

            consume(")")

            return expression

        return parse_predicate()

    def parse_and():

        expression = parse_primary()

        while peek() == "and":

            consume("and")

            expression = (
                "and",
                expression,
                parse_primary()
            )

        return expression

    def parse_or():

        expression = parse_and()

        while peek() == "or":

            consume("or")

            expression = (
                "or",
                expression,
                parse_and()
            )

        return expression

    result = parse_or()

    if position != len(tokens):

        raise ValueError(
            "Unexpected tokens in notification CHECK expression."
        )

    return result

def check_constraint_exists(
    cursor,
    table_name,
    constraint_name,
    expected_clause,
    normalizer=normalize_check_clause
):
    """
    Check whether an enforced CHECK constraint exists
    with the expected definition.

    Incompatible constraints require manual review.
    """

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT
            tc.enforced,
            cc.check_clause
        FROM information_schema.table_constraints tc
        JOIN information_schema.check_constraints cc
          ON cc.constraint_schema = tc.constraint_schema
         AND cc.constraint_name = tc.constraint_name
        WHERE tc.table_schema = %s
          AND tc.table_name = %s
          AND tc.constraint_name = %s
          AND tc.constraint_type = 'CHECK'
    """, (
        DATABASE_NAME,
        table_name,
        constraint_name
    ))

    row = cursor.fetchone()

    if row is None:
        return False

    enforced, actual_clause = row

    if enforced != "YES":

        raise RuntimeError(
            f"CHECK constraint is not enforced: "
            f"{table_name}.{constraint_name}"
        )

    # ----------------------------------------
    # Compare normalized CHECK expressions
    # ----------------------------------------

    try:

        actual_comparison = normalizer(
            actual_clause
        )

        expected_comparison = normalizer(
            expected_clause
        )

    except ValueError as error:

        raise RuntimeError(
            f"Unable to validate CHECK constraint: "
            f"{table_name}.{constraint_name}"
        ) from error

    if actual_comparison != expected_comparison:

        raise RuntimeError(
            f"Incompatible CHECK constraint: "
            f"{table_name}.{constraint_name}"
        )

    return True

# ============================================================
# EVENT TABLE MIGRATIONS
# ============================================================

def update_events_table(cursor):

    validate_migration_database(cursor)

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

    validate_migration_database(cursor)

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
            ALTER TABLE `inventory`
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
        `inventory_categories` (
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
        `inventory_categories` (name)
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

    validate_migration_database(cursor)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS
        `schema_migrations` (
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

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT COUNT(*)
        FROM `schema_migrations`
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

    validate_migration_database(cursor)

    cursor.execute("""
        INSERT INTO `schema_migrations` (
            migration_name
        )
        VALUES (%s)
    """, (
        migration_name,
    ))

    print(f"Recorded migration: {migration_name}")


# ============================================================
# EVENT INVENTORY INTEGRITY MIGRATION
# ============================================================

def get_event_inventory_constraints(cursor):
    """
    Detect equivalent allocation constraints by definition.
    Preserve existing constraint names and definitions.
    """

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT engine
        FROM information_schema.tables
        WHERE table_schema = %s
          AND table_name = 'event_inventory'
    """, (DATABASE_NAME,))

    if cursor.fetchone() != ('InnoDB',):
        raise RuntimeError("Event inventory must use InnoDB.")

    cursor.execute("""
        SELECT column_name, column_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'event_inventory'
    """, (DATABASE_NAME,))

    columns = {
        name: (kind.lower(), nullable)
        for name, kind, nullable in cursor.fetchall()
    }

    for name in (
        "id", "event_id", "inventory_id",
        "quantity_allocated", "quantity_distributed",
        "quantity_returned", "quantity_consumed"
    ):
        if columns.get(name) not in (
            ("int", "NO"), ("int(11)", "NO")
        ):
            raise RuntimeError(
                f"Incompatible event_inventory.{name}."
            )

    cursor.execute("""
        SELECT index_name, column_name, non_unique,
               sub_part, index_type
        FROM information_schema.statistics
        WHERE table_schema = %s
          AND table_name = 'event_inventory'
        ORDER BY index_name, seq_in_index
    """, (DATABASE_NAME,))

    indexes = {}

    for name, *definition in cursor.fetchall():
        indexes.setdefault(name.lower(), []).append(definition)

    unique_found = False

    for name, rows in indexes.items():
        equivalent = (
            len(rows) == 2
            and {row[0] for row in rows} == {
                "event_id", "inventory_id"
            }
            and all(
                row[1] == 0
                and row[2] is None
                and row[3].upper() == "BTREE"
                for row in rows
            )
        )

        if name == "uq_event_inventory" and not equivalent:
            raise RuntimeError(
                "Incompatible uq_event_inventory index."
            )

        unique_found = unique_found or equivalent

    cursor.execute("""
        SELECT tc.constraint_name, tc.enforced, cc.check_clause
        FROM information_schema.table_constraints tc
        JOIN information_schema.check_constraints cc
          ON cc.constraint_schema = tc.constraint_schema
         AND cc.constraint_name = tc.constraint_name
        WHERE tc.table_schema = %s
          AND tc.table_name = 'event_inventory'
          AND tc.constraint_type = 'CHECK'
    """, (DATABASE_NAME,))

    distribution_found = False

    for name, enforced, clause in cursor.fetchall():
        # Accept only a complete simple comparison, optionally
        # surrounded by balanced outer parentheses.
        normalized = clause.strip().lower()

        while normalized.startswith("(") and normalized.endswith(")"):
            normalized = normalized[1:-1].strip()

        equivalent = re.fullmatch(
            r"(?:`quantity_distributed`|quantity_distributed)\s*<=\s*"
            r"(?:`quantity_allocated`|quantity_allocated)"
            r"|(?:`quantity_allocated`|quantity_allocated)\s*>=\s*"
            r"(?:`quantity_distributed`|quantity_distributed)",
            normalized
        ) is not None

        if name.lower() == "chk_event_inventory_distribution" and (
            not equivalent or enforced != "YES"
        ):
            raise RuntimeError(
                "Incompatible event inventory distribution CHECK."
            )

        if equivalent and enforced == "YES":
            distribution_found = True

    return unique_found, distribution_found


def validate_event_inventory_records(cursor):
    """Reject incompatible records without changing their data."""

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT event_id, inventory_id
            FROM event_inventory
            GROUP BY event_id, inventory_id
            HAVING COUNT(*) > 1
        ) duplicates
    """)

    if cursor.fetchone()[0]:
        raise RuntimeError(
            "Duplicate event inventory allocations found. "
            "Manual review required."
        )

    cursor.execute("""
        SELECT COUNT(*)
        FROM event_inventory
        WHERE quantity_allocated < 0
           OR quantity_distributed < 0
           OR quantity_distributed > quantity_allocated
           OR quantity_returned < 0
           OR quantity_consumed < 0
    """)

    if cursor.fetchone()[0]:
        raise RuntimeError(
            "Invalid event inventory quantities found. "
            "Manual review required."
        )


def validate_event_inventory_structure(cursor):
    """Validate the allocation constraints and existing records."""

    if not all(get_event_inventory_constraints(cursor)):
        raise RuntimeError(
            "Required event inventory constraints are missing."
        )

    validate_event_inventory_records(cursor)

    print("Event inventory integrity validated")


def update_event_inventory_integrity(cursor):
    """
    Run under the setup lock with application writers stopped.
    MySQL DDL implicitly commits; the caller commits the marker.
    """

    validate_migration_database(cursor)

    if migration_exists(cursor, EVENT_INVENTORY_MIGRATION):
        validate_event_inventory_structure(cursor)
        print("Event inventory integrity migration already completed")
        return

    unique_found, distribution_found = (
        get_event_inventory_constraints(cursor)
    )

    validate_event_inventory_records(cursor)

    # Add only missing constraints in one ALTER statement.
    additions = []

    if not unique_found:
        additions.append(
            "ADD UNIQUE KEY uq_event_inventory (event_id, inventory_id)"
        )

    if not distribution_found:
        additions.append(
            "ADD CONSTRAINT chk_event_inventory_distribution "
            "CHECK (quantity_distributed <= quantity_allocated)"
        )

    if additions:
        cursor.execute(
            "ALTER TABLE `event_inventory` " + ", ".join(additions)
        )

    validate_event_inventory_structure(cursor)

    record_migration(cursor, EVENT_INVENTORY_MIGRATION)

    print("Event inventory integrity migration completed")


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

    validate_migration_database(cursor)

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
# PERSON TABLE COLUMN MIGRATIONS
# ============================================================

def update_person_columns(
    cursor,
    table_name,
    statuses,
    new_becomes
):
    """
    Rename name to fullname and replace the legacy
    'new' status in an existing person table.

    Tables already matching schema.sql are unchanged.
    """

    validate_migration_database(cursor)

    table = f"`{DATABASE_NAME}`.`{table_name}`"

    has_name = column_exists(cursor, table_name, "name")
    has_fullname = column_exists(cursor, table_name, "fullname")

    if has_name and has_fullname:

        raise RuntimeError(
            f"{table_name} has both name and fullname. "
            f"Manual review required."
        )

    if has_name:

        cursor.execute(
            f"ALTER TABLE {table} "
            f"RENAME COLUMN `name` TO `fullname`"
        )

        print(f"Renamed column: {table_name}.name to fullname")

    cursor.execute("""
        SELECT column_type
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = 'status'
    """, (
        DATABASE_NAME,
        table_name
    ))

    if "'new'" in cursor.fetchone()[0]:

        allowed = ", ".join(f"'{s}'" for s in statuses)

        # Temporarily allow both old and new values.

        cursor.execute(
            f"ALTER TABLE {table} MODIFY COLUMN `status` "
            f"ENUM('new', {allowed}) NOT NULL DEFAULT 'active'"
        )

        # Convert existing records.

        cursor.execute(
            f"UPDATE {table} SET status = %s WHERE status = 'new'",
            (new_becomes,)
        )

        # Remove the old value.

        cursor.execute(
            f"ALTER TABLE {table} MODIFY COLUMN `status` "
            f"ENUM({allowed}) NOT NULL DEFAULT 'active'"
        )

        print(f"Updated status values: {table_name}.status")


# ============================================================
# DONOR TABLE MIGRATIONS
# ============================================================

def update_donors_table(cursor):

    validate_migration_database(cursor)

    update_person_columns(
        cursor,
        "donors",
        ("active", "lapsed"),
        "active"
    )

    add_user_relationship(
        cursor,
        "donors",
        "fk_donors_user"
    )

    print("Donors table updates completed")


# ============================================================
# DONATION PRECISION MIGRATION
# ============================================================

def get_donation_amount_column(cursor):
    """Inspect the donor total column without modifying it."""

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT column_type, is_nullable, column_default,
               extra, column_comment
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'donors'
          AND column_name = 'amount_donated'
    """, (DATABASE_NAME,))

    row = cursor.fetchone()

    if row is None:
        raise RuntimeError("Missing donors.amount_donated column.")

    return tuple(row)


def validate_donation_precision_structure(cursor):
    """Validate the exact monetary column definition."""

    kind, nullable, default, extra, comment = (
        get_donation_amount_column(cursor)
    )

    if (
        kind.lower() != "decimal(15,2)"
        or nullable != "NO"
        or str(default) not in ("0", "0.0", "0.00")
        or extra
    ):
        raise RuntimeError(
            "Incompatible donors.amount_donated definition. "
            "Manual review required."
        )

    print("Donation precision structure validated")


def update_donation_precision(cursor):
    """
    Widen the signed integer donor total to exact decimal currency.

    Run under the database setup lock with application writers stopped.
    Every signed INT value fits exactly in DECIMAL(15,2).
    Do not recalculate historical totals from donation records.
    MySQL DDL implicitly commits; the caller commits the marker.
    """

    validate_migration_database(cursor)

    if migration_exists(cursor, DONATION_PRECISION_MIGRATION):
        validate_donation_precision_structure(cursor)
        print("Donation precision migration already completed")
        return

    kind, nullable, default, extra, comment = (
        get_donation_amount_column(cursor)
    )

    if kind.lower() in ("int", "int(11)"):
        if nullable != "NO" or str(default) != "0" or extra or comment:
            raise RuntimeError(
                "Unrecognized legacy donors.amount_donated definition. "
                "Manual review required."
            )

        cursor.execute(f"""
            ALTER TABLE `{DATABASE_NAME}`.`donors`
            MODIFY COLUMN `amount_donated`
                DECIMAL(15,2) NOT NULL DEFAULT 0.00
        """)

        print("Updated donors.amount_donated to DECIMAL(15,2)")

    validate_donation_precision_structure(cursor)
    record_migration(cursor, DONATION_PRECISION_MIGRATION)

    print("Donation precision migration completed")


# ============================================================
# VOLUNTEER TABLE MIGRATIONS
# ============================================================

def update_volunteers_table(cursor):

    validate_migration_database(cursor)

    update_person_columns(
        cursor,
        "volunteers",
        ("active", "inactive", "pending"),
        "pending"
    )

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

    validate_migration_database(cursor)

    # Registration form fields
    add_missing_columns(
        cursor,
        "attendees",
        {
            "name": "VARCHAR(150) NULL",
            "volunteer_interest": "BOOLEAN NOT NULL DEFAULT FALSE",
            "first_shared_at": "DATE NULL"
        }
    )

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

    validate_migration_database(cursor)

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
# NOTIFICATION CHANNEL MIGRATION
# ============================================================

def validate_notification_channel_structure(cursor):
    """
    Validate SMS notification preferences and phone
    verification support.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Validate SMS notification preference
    # ----------------------------------------

    cursor.execute("""
        SELECT
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'user_preferences'
          AND column_name = 'sms_notifications'
    """, (
        DATABASE_NAME,
    ))

    sms_column = cursor.fetchone()

    if (
        sms_column is None
        or sms_column[0].lower() != "tinyint(1)"
        or sms_column[1] != "NO"
        or str(sms_column[2]) != "0"
        or sms_column[3]
    ):

        raise RuntimeError(
            "Invalid user_preferences.sms_notifications "
            "column definition."
        )

    # ----------------------------------------
    # Validate phone verification timestamp
    # ----------------------------------------

    cursor.execute("""
        SELECT
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'user_profiles'
          AND column_name = 'phone_verified_at'
    """, (
        DATABASE_NAME,
    ))

    phone_column = cursor.fetchone()

    if (
        phone_column is None
        or phone_column[0].lower() != "datetime"
        or phone_column[1] != "YES"
        or phone_column[2] is not None
        or phone_column[3]
    ):

        raise RuntimeError(
            "Invalid user_profiles.phone_verified_at "
            "column definition."
        )

    # ----------------------------------------
    # Validate existing SMS preferences
    # ----------------------------------------

    cursor.execute("""
        SELECT COUNT(*)
        FROM `user_preferences`
        WHERE sms_notifications IS NULL
           OR sms_notifications NOT IN (0, 1)
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Invalid SMS notification preferences found. "
            "Manual review required."
        )

    # ----------------------------------------
    # Validate phone verification records
    # ----------------------------------------

    cursor.execute("""
        SELECT COUNT(*)
        FROM `user_profiles`
        WHERE phone_verified_at IS NOT NULL
          AND (
              phone IS NULL
              OR TRIM(phone) = ''
          )
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Verified phone records exist without "
            "a phone number. Manual review required."
        )

    print(
        "Notification channel structure validated"
    )


def update_notification_channels(cursor):
    """
    Add SMS notification preferences and phone
    verification support.

    Existing users are not automatically subscribed
    to SMS notifications.

    Existing phone numbers are not automatically
    marked as verified.

    Run under the database setup lock with application
    writers stopped.

    MySQL DDL implicitly commits. The caller commits
    the migration record after successful validation.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Check migration history
    # ----------------------------------------

    if migration_exists(
        cursor,
        NOTIFICATION_CHANNEL_MIGRATION
    ):

        validate_notification_channel_structure(cursor)

        print(
            "Notification channel migration "
            "already completed"
        )

        return

    # ----------------------------------------
    # Add SMS notification preferences
    # ----------------------------------------

    required_preference_columns = {
        "sms_notifications": (
            "BOOLEAN NOT NULL DEFAULT FALSE "
            "AFTER email_notifications"
        )
    }

    add_missing_columns(
        cursor,
        "user_preferences",
        required_preference_columns
    )

    # ----------------------------------------
    # Add phone verification support
    # ----------------------------------------

    required_profile_columns = {
        "phone_verified_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER phone"
        )
    }

    add_missing_columns(
        cursor,
        "user_profiles",
        required_profile_columns
    )

    # ----------------------------------------
    # Validate completed migration
    # ----------------------------------------

    validate_notification_channel_structure(cursor)

    # ----------------------------------------
    # Record completed migration
    # ----------------------------------------

    record_migration(
        cursor,
        NOTIFICATION_CHANNEL_MIGRATION
    )

    print(
        "Notification channel migration completed"
    )

# ============================================================
# ACCOUNT APPLICATION ROLE MIGRATION
# ============================================================

def index_exists(cursor, table_name, index_name, expected_columns):
    """
    Check whether an index exists with the expected
    column definitions.
    """

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT column_name, non_unique, sub_part, index_type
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

    rows = cursor.fetchall()

    if not rows:
        return False

    if (
        [row[0] for row in rows] != list(expected_columns)
        or any(
            row[1] != 1
            or row[2] is not None
            or row[3].upper() != "BTREE"
            for row in rows
        )
    ):
        raise RuntimeError(
            f"Incompatible index: {table_name}.{index_name}"
        )

    return True


# Required account application indexes

APPLICATION_INDEXES = {
    "idx_application_requested_role": (
        "requested_role_id",
    ),
    "idx_application_user_role_status": (
        "user_id",
        "requested_role_id",
        "application_status"
    )
}

def validate_application_role_structure(cursor):
    """
    Validate the requested role column, foreign key,
    indexes and existing application records.

    Volunteer is the only authorization role that
    users may request through an application.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Validate requested role column
    # ----------------------------------------

    cursor.execute("""
        SELECT
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'account_applications'
          AND column_name = 'requested_role_id'
    """, (
        DATABASE_NAME,
    ))

    row = cursor.fetchone()

    if (
        row is None
        or row[0].lower() not in ("int", "int(11)")
        or row[1] != "NO"
        or row[2] is not None
        or row[3]
    ):
        raise RuntimeError(
            "Invalid account_applications.requested_role_id "
            "column definition."
        )

    # ----------------------------------------
    # Validate requested role foreign key
    # ----------------------------------------

    cursor.execute("""
        SELECT
            k.column_name,
            k.referenced_table_schema,
            k.referenced_table_name,
            k.referenced_column_name,
            r.delete_rule
        FROM information_schema.key_column_usage k
        JOIN information_schema.referential_constraints r
          ON r.constraint_schema = k.constraint_schema
         AND r.constraint_name = k.constraint_name
         AND r.table_name = k.table_name
        WHERE k.table_schema = %s
          AND k.table_name = 'account_applications'
          AND k.constraint_name =
              'fk_application_requested_role'
        ORDER BY k.ordinal_position
    """, (
        DATABASE_NAME,
    ))

    expected_relationship = [
        (
            "requested_role_id",
            DATABASE_NAME,
            "roles",
            "id",
            "RESTRICT"
        )
    ]

    if cursor.fetchall() != expected_relationship:

        raise RuntimeError(
            "Missing or incompatible application role "
            "foreign key."
        )

    foreign_key_exists(
        cursor,
        "account_applications",
        "requested_role_id",
        "roles",
        "id",
        "RESTRICT"
    )

    # ----------------------------------------
    # Validate application indexes
    # ----------------------------------------

    for name, columns in APPLICATION_INDEXES.items():

        if not index_exists(
            cursor,
            "account_applications",
            name,
            columns
        ):

            raise RuntimeError(
                f"Missing application index: {name}"
            )

    # ----------------------------------------
    # Validate Volunteer-only applications
    # ----------------------------------------
    #
    # Attendee and Donor accounts are self-service.
    #
    # Admin privileges cannot be requested through
    # account applications.
    #
    # ----------------------------------------

    cursor.execute("""
        SELECT COUNT(*)
        FROM `account_applications` a
        LEFT JOIN `roles` r
          ON r.id = a.requested_role_id
        WHERE r.id IS NULL
           OR r.name <> 'Volunteer'
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Existing applications contain invalid or "
            "non-Volunteer roles. Manual review required."
        )

    print("Account application role structure validated")

def update_account_applications_table(cursor):
    """
    Add requested authorization role tracking to
    the existing account applications table.

    Volunteer is the only authorization role available
    through applications.

    Existing accounts and application records must
    not be deleted or overwritten.

    Run under the database setup lock with application
    writers stopped.

    MySQL DDL implicitly commits. The caller commits
    the migration record after successful validation.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Check migration history
    # ----------------------------------------

    if migration_exists(
        cursor,
        APPLICATION_ROLE_MIGRATION
    ):

        validate_application_role_structure(cursor)

        print(
            "Application role migration already completed"
        )

        return

    # ----------------------------------------
    # Check existing application structure
    # ----------------------------------------

    if not column_exists(
        cursor,
        "account_applications",
        "requested_role_id"
    ):

        # Never guess the requested role of an
        # existing application.

        cursor.execute("""
            SELECT COUNT(*)
            FROM `account_applications`
        """)

        if cursor.fetchone()[0]:

            raise RuntimeError(
                "Legacy applications exist without "
                "requested roles. Manual review required "
                "before migration."
            )

        # ----------------------------------------
        # Add requested role tracking
        # ----------------------------------------

        cursor.execute("""
            ALTER TABLE
                `account_applications`

            ADD COLUMN requested_role_id
                INT NOT NULL AFTER user_id,

            ADD INDEX idx_application_requested_role (
                requested_role_id
            ),

            ADD INDEX idx_application_user_role_status (
                user_id,
                requested_role_id,
                application_status
            ),

            ADD CONSTRAINT fk_application_requested_role
                FOREIGN KEY (requested_role_id)
                REFERENCES `roles` (id)
                ON DELETE RESTRICT
        """)

        print(
            "Added requested role tracking to "
            "account_applications"
        )

    # ----------------------------------------
    # Validate completed migration
    # ----------------------------------------

    validate_application_role_structure(cursor)

    # ----------------------------------------
    # Record completed migration
    # ----------------------------------------

    record_migration(
        cursor,
        APPLICATION_ROLE_MIGRATION
    )

    print(
        "Account application role migration completed"
    )


# ============================================================
# TOKEN LIFECYCLE MIGRATION
# ============================================================

# Trusted table names and constraint prefixes.

TOKEN_LIFECYCLE_TABLES = {
    "password_reset_tokens": "password_reset",
    "email_verification_tokens": "email_verification"
}


def get_token_lifecycle_constraints(table_name):
    """
    Return the expected CHECK constraints for a
    supported account security token table.
    """

    prefix = TOKEN_LIFECYCLE_TABLES.get(table_name)

    if prefix is None:

        raise ValueError(
            "Invalid token lifecycle migration table."
        )

    return {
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

def validate_token_timestamp_columns(cursor, table_name):
    """
    Validate timestamp column definitions required
    by the token lifecycle migration.
    """

    validate_migration_database(cursor)

    if table_name not in TOKEN_LIFECYCLE_TABLES:

        raise ValueError(
            "Invalid token lifecycle migration table."
        )

    cursor.execute("""
        SELECT
            column_name,
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name IN (
              'created_at',
              'expires_at',
              'used_at',
              'invalidated_at'
          )
    """, (
        DATABASE_NAME,
        table_name
    ))

    columns = {
        row[0]: row[1:]
        for row in cursor.fetchall()
    }

    required_columns = {
        "created_at": "NO",
        "expires_at": "NO",
        "used_at": "YES",
        "invalidated_at": "YES"
    }

    for column_name, expected_nullable in (
        required_columns.items()
    ):

        column = columns.get(column_name)

        if column is None:

            raise RuntimeError(
                f"Missing token timestamp column: "
                f"{table_name}.{column_name}"
            )

        (
            column_type,
            is_nullable,
            column_default,
            extra
        ) = column

        if (
            column_type.lower() != "datetime"
            or is_nullable != expected_nullable
        ):

            raise RuntimeError(
                f"Incompatible token timestamp column: "
                f"{table_name}.{column_name}"
            )

        if column_name == "created_at":

            if (
                str(column_default).upper() not in (
                    "CURRENT_TIMESTAMP",
                    "CURRENT_TIMESTAMP()"
                )
                or extra.upper() not in (
                    "",
                    "DEFAULT_GENERATED"
                )
            ):

                raise RuntimeError(
                    f"Invalid creation timestamp definition: "
                    f"{table_name}.{column_name}"
                )

        else:

            if column_default is not None or extra:

                raise RuntimeError(
                    f"Invalid token timestamp definition: "
                    f"{table_name}.{column_name}"
                )

    print(
        f"Token timestamp columns validated: "
        f"{table_name}"
    )


def validate_token_lifecycle_records(cursor, table_name):
    """
    Validate existing token lifecycle records.

    Historical token records must not be deleted,
    overwritten or automatically reclassified.

    Incompatible records require manual review.
    """

    validate_migration_database(cursor)

    if table_name not in TOKEN_LIFECYCLE_TABLES:

        raise ValueError(
            "Invalid token lifecycle migration table."
        )

    cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM `{DATABASE_NAME}`.`{table_name}`
        WHERE expires_at <= created_at
           OR (
               used_at IS NOT NULL
               AND invalidated_at IS NOT NULL
           )
           OR (
               used_at IS NOT NULL
               AND (
                   used_at < created_at
                   OR used_at >= expires_at
               )
           )
           OR (
               invalidated_at IS NOT NULL
               AND invalidated_at < created_at
           )
        """
    )

    invalid_count = cursor.fetchone()[0]

    if invalid_count:

        raise RuntimeError(
            f"{table_name} contains "
            f"{invalid_count} incompatible token records. "
            f"Manual review required before migration."
        )

    print(
        f"Token lifecycle records validated: "
        f"{table_name}"
    )


def validate_token_lifecycle_structure(cursor):
    """
    Validate token lifecycle columns, enforced CHECK
    constraints and existing token records.
    """

    validate_migration_database(cursor)

    for table_name in TOKEN_LIFECYCLE_TABLES:

        # ----------------------------------------
        # Validate timestamp columns
        # ----------------------------------------

        validate_token_timestamp_columns(
            cursor,
            table_name
        )

        # ----------------------------------------
        # Validate CHECK constraints
        # ----------------------------------------

        constraints = get_token_lifecycle_constraints(
            table_name
        )

        for constraint_name, clause in constraints.items():

            if not check_constraint_exists(
                cursor,
                table_name,
                constraint_name,
                clause
            ):

                raise RuntimeError(
                    f"Missing token CHECK constraint: "
                    f"{table_name}.{constraint_name}"
                )

        # ----------------------------------------
        # Validate existing records
        # ----------------------------------------

        validate_token_lifecycle_records(
            cursor,
            table_name
        )

    print(
        "Token lifecycle structure validated"
    )

def update_token_lifecycle(cursor):
    """
    Separate successful token consumption from
    deliberate token invalidation.

    Existing token records are preserved.

    Run under the database setup lock with all
    application writers stopped.

    MySQL DDL implicitly commits. The caller commits
    the migration record after successful validation.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Check migration history
    # ----------------------------------------

    if migration_exists(
        cursor,
        TOKEN_LIFECYCLE_MIGRATION
    ):

        validate_token_lifecycle_structure(cursor)

        print(
            "Token lifecycle migration "
            "already completed"
        )

        return

    # ----------------------------------------
    # Add token invalidation timestamps
    # ----------------------------------------

    required_columns = {
        "invalidated_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER used_at"
        )
    }

    for table_name in TOKEN_LIFECYCLE_TABLES:

        add_missing_columns(
            cursor,
            table_name,
            required_columns
        )

    # ----------------------------------------
    # Validate both tables before adding
    # lifecycle constraints
    # ----------------------------------------

    for table_name in TOKEN_LIFECYCLE_TABLES:

        validate_token_timestamp_columns(
            cursor,
            table_name
        )

        validate_token_lifecycle_records(
            cursor,
            table_name
        )

    # ----------------------------------------
    # Install missing CHECK constraints
    # ----------------------------------------

    for table_name in TOKEN_LIFECYCLE_TABLES:

        constraints = get_token_lifecycle_constraints(
            table_name
        )

        for constraint_name, clause in constraints.items():

            if not check_constraint_exists(
                cursor,
                table_name,
                constraint_name,
                clause
            ):

                cursor.execute(
                    f"ALTER TABLE "
                    f"`{DATABASE_NAME}`.`{table_name}` "
                    f"ADD CONSTRAINT `{constraint_name}` "
                    f"CHECK ({clause})"
                )

                print(
                    f"Added token CHECK constraint: "
                    f"{table_name}.{constraint_name}"
                )

            else:

                print(
                    f"Token CHECK constraint already exists: "
                    f"{table_name}.{constraint_name}"
                )

    # ----------------------------------------
    # Validate completed migration
    # ----------------------------------------

    validate_token_lifecycle_structure(cursor)

    # ----------------------------------------
    # Record completed migration
    # ----------------------------------------

    record_migration(
        cursor,
        TOKEN_LIFECYCLE_MIGRATION
    )

    print(
        "Token lifecycle migration completed"
    )

# ============================================================
# NOTIFICATION DELIVERY LIFECYCLE MIGRATION
# ============================================================

NOTIFICATION_DELIVERY_COLUMNS = {
    "notifications": {

        "in_app_visible": (
            "BOOLEAN NOT NULL DEFAULT TRUE "
            "AFTER notification_type"
        )
    },

    "notification_deliveries": {

        "last_attempt_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER created_at"
        ),

        "next_attempt_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER last_attempt_at"
        ),

        "cancelled_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER sent_at"
        ),

        "processing_started_at": (
            "DATETIME NULL DEFAULT NULL "
            "AFTER cancelled_at"
        ),

        "claim_token": (
            "CHAR(64) "
            "CHARACTER SET ascii "
            "COLLATE ascii_bin "
            "NULL DEFAULT NULL "
            "AFTER processing_started_at"
        ),

        "provider_message_id": (
            "VARCHAR(255) NULL DEFAULT NULL "
            "AFTER claim_token"
        )
    }
}


LEGACY_DELIVERY_STATUS_TYPE = (
    "enum('Pending','Sent','Failed')"
)


DELIVERY_STATUS_TYPE = (
    "enum('Pending','Processing','Sent',"
    "'Failed','Cancelled')"
)


NOTIFICATION_DELIVERY_INDEXES = {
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


LEGACY_NOTIFICATION_INDEXES = {
    (
        "notifications",
        "idx_user_notifications"
    ): (
        "user_id",
        "is_read",
        "created_at"
    ),

    (
        "notification_deliveries",
        "idx_delivery_status"
    ): (
        "delivery_status",
    )
}


NOTIFICATION_DELIVERY_CONSTRAINTS = {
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

def update_notification_delivery_status(cursor):
    """
    Expand the delivery status enumeration without
    changing existing delivery status values.
    """

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'notification_deliveries'
          AND column_name = 'delivery_status'
    """, (
        DATABASE_NAME,
    ))

    column = cursor.fetchone()

    if column is None:

        raise RuntimeError(
            "Notification delivery status column is missing."
        )

    column_type, nullable, default, extra = column

    if (
        nullable != "NO"
        or default != "Pending"
        or extra
    ):

        raise RuntimeError(
            "Incompatible delivery status column definition."
        )

    if column_type == DELIVERY_STATUS_TYPE:

        print(
            "Notification delivery statuses already updated"
        )

        return

    if column_type != LEGACY_DELIVERY_STATUS_TYPE:

        raise RuntimeError(
            "Unrecognized delivery status enumeration. "
            "Manual review required."
        )

    cursor.execute("""
        SELECT COUNT(*)
        FROM notification_deliveries
        WHERE delivery_status NOT IN (
            'Pending',
            'Sent',
            'Failed'
        )
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Invalid legacy delivery statuses found."
        )

    cursor.execute(f"""
        ALTER TABLE notification_deliveries
        MODIFY COLUMN delivery_status
            {DELIVERY_STATUS_TYPE}
            NOT NULL DEFAULT 'Pending'
    """)

    print(
        "Notification delivery statuses updated"
    )


def validate_notification_foundation(cursor):
    """
    Validate the foundational notification table structure.

    This validation supports both legacy and upgraded
    notification tables.

    Incompatible definitions require manual review.
    """

    validate_migration_database(cursor)

    expected_columns = {
        "notifications": {
            "id": ("bigint", "NO", None, "auto_increment"),
            "user_id": ("int", "NO", None, ""),
            "event_id": ("int", "YES", None, ""),
            "title": ("varchar(150)", "NO", None, ""),
            "message": ("text", "NO", None, ""),
            "notification_type": (
                "varchar(50)", "NO", None, ""
            ),
            "is_read": ("tinyint(1)", "NO", "0", ""),
            "read_at": ("datetime", "YES", None, "")
        },

        "notification_deliveries": {
            "id": ("bigint", "NO", None, "auto_increment"),
            "notification_id": ("bigint", "NO", None, ""),
            "channel": (
                "enum('Email','SMS')", "NO", None, ""
            ),
            "attempt_count": ("int", "NO", "0", ""),
            "sent_at": ("datetime", "YES", None, ""),
            "error_message": ("text", "YES", None, "")
        }
    }

    # ----------------------------------------
    # Validate storage engines and columns
    # ----------------------------------------

    for table_name, required_columns in (
        expected_columns.items()
    ):

        cursor.execute("""
            SELECT engine
            FROM information_schema.tables
            WHERE table_schema = %s
              AND table_name = %s
              AND table_type = 'BASE TABLE'
        """, (
            DATABASE_NAME,
            table_name
        ))

        engine = cursor.fetchone()

        if (
            engine is None
            or engine[0] != "InnoDB"
        ):

            raise RuntimeError(
                f"{table_name} must use InnoDB."
            )

        cursor.execute("""
            SELECT
                column_name,
                column_type,
                is_nullable,
                column_default,
                extra
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = %s
        """, (
            DATABASE_NAME,
            table_name
        ))

        columns = {
            row[0]: tuple(row[1:])
            for row in cursor.fetchall()
        }

        for column_name, expected in (
            required_columns.items()
        ):

            column = columns.get(column_name)

            if column is None:

                raise RuntimeError(
                    f"Missing notification foundation column: "
                    f"{table_name}.{column_name}"
                )

            column_type, nullable, default, extra = column

            # Support legacy integer display widths.

            if column_type == "int(11)":
                column_type = "int"

            elif column_type == "bigint(20)":
                column_type = "bigint"

            actual = (
                column_type,
                nullable,
                None if default is None else str(default),
                extra
            )

            if actual != expected:

                raise RuntimeError(
                    f"Incompatible notification foundation "
                    f"column: {table_name}.{column_name}"
                )

        # ----------------------------------------
        # Validate creation timestamp
        # ----------------------------------------

        created_at = columns.get("created_at")

        if (
            created_at is None
            or created_at[0] != "datetime"
            or created_at[1] != "NO"
            or str(created_at[2]).upper() not in (
                "CURRENT_TIMESTAMP",
                "CURRENT_TIMESTAMP()"
            )
            or created_at[3].upper() not in (
                "",
                "DEFAULT_GENERATED"
            )
        ):

            raise RuntimeError(
                f"Invalid creation timestamp: "
                f"{table_name}.created_at"
            )

        # ----------------------------------------
        # Validate primary key
        # ----------------------------------------

        cursor.execute("""
            SELECT
                column_name,
                non_unique,
                sub_part
            FROM information_schema.statistics
            WHERE table_schema = %s
              AND table_name = %s
              AND index_name = 'PRIMARY'
            ORDER BY seq_in_index
        """, (
            DATABASE_NAME,
            table_name
        ))

        if cursor.fetchall() != [
            ("id", 0, None)
        ]:

            raise RuntimeError(
                f"Invalid primary key: {table_name}"
            )

    # ----------------------------------------
    # Validate notification foreign keys
    # ----------------------------------------

    expected_relationships = {
        "notifications": {
            (
                "user_id",
                DATABASE_NAME,
                "users",
                "id",
                "CASCADE"
            ),
            (
                "event_id",
                DATABASE_NAME,
                "events",
                "id",
                "SET NULL"
            )
        },

        "notification_deliveries": {
            (
                "notification_id",
                DATABASE_NAME,
                "notifications",
                "id",
                "CASCADE"
            )
        }
    }

    for table_name, expected in (
        expected_relationships.items()
    ):

        cursor.execute("""
            SELECT
                kcu.constraint_name,
                kcu.column_name,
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
              AND kcu.referenced_table_name IS NOT NULL
            ORDER BY
                kcu.constraint_name,
                kcu.ordinal_position
        """, (
            DATABASE_NAME,
            table_name
        ))

        relationships = {}

        for row in cursor.fetchall():

            relationships.setdefault(
                row[0],
                []
            ).append(
                tuple(row[1:])
            )

        if (
            any(
                len(rows) != 1
                for rows in relationships.values()
            )
            or len(relationships) != len(expected)
            or {
                rows[0]
                for rows in relationships.values()
            } != expected
        ):

            raise RuntimeError(
                f"Missing or incompatible foreign keys: "
                f"{table_name}"
            )

    # ----------------------------------------
    # Validate unique delivery channels
    # ----------------------------------------

    cursor.execute("""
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

    unique_indexes = {}

    for name, column, prefix in cursor.fetchall():

        unique_indexes.setdefault(
            name,
            []
        ).append(
            (column, prefix)
        )

    if [
        ("notification_id", None),
        ("channel", None)
    ] not in unique_indexes.values():

        raise RuntimeError(
            "Missing unique notification delivery "
            "channel constraint."
        )

    print(
        "Notification foundation structure validated"
    )

def validate_notification_delivery_columns(cursor):
    """
    Validate notification lifecycle column definitions.
    """

    validate_migration_database(cursor)

    expected_columns = {
        "notifications": {

            "in_app_visible": (
                "tinyint(1)",
                "NO",
                "1"
            ),

            "is_read": (
                "tinyint(1)",
                "NO",
                "0"
            ),

            "read_at": (
                "datetime",
                "YES",
                None
            )
        },

        "notification_deliveries": {

            "delivery_status": (
                DELIVERY_STATUS_TYPE,
                "NO",
                "Pending"
            ),

            "last_attempt_at": (
                "datetime",
                "YES",
                None
            ),

            "next_attempt_at": (
                "datetime",
                "YES",
                None
            ),

            "sent_at": (
                "datetime",
                "YES",
                None
            ),

            "cancelled_at": (
                "datetime",
                "YES",
                None
            ),

            "processing_started_at": (
                "datetime",
                "YES",
                None
            ),

            "claim_token": (
                "char(64)",
                "YES",
                None
            ),

            "provider_message_id": (
                "varchar(255)",
                "YES",
                None
            )
        }
    }

    for table_name, required_columns in (
        expected_columns.items()
    ):

        cursor.execute("""
            SELECT
                column_name,
                column_type,
                is_nullable,
                column_default,
                extra,
                character_set_name,
                collation_name
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = %s
        """, (
            DATABASE_NAME,
            table_name
        ))

        columns = {
            row[0]: row[1:]
            for row in cursor.fetchall()
        }

        for column_name, expected in (
            required_columns.items()
        ):

            column = columns.get(column_name)

            if column is None:

                raise RuntimeError(
                    f"Missing notification column: "
                    f"{table_name}.{column_name}"
                )

            (
                column_type,
                nullable,
                default,
                extra,
                charset,
                collation
            ) = column

            actual = (
                column_type,
                nullable,
                None if default is None else str(default)
            )

            if actual != expected or extra:

                raise RuntimeError(
                    f"Incompatible notification column: "
                    f"{table_name}.{column_name}"
                )

            if column_name == "claim_token":

                if (
                    charset != "ascii"
                    or collation != "ascii_bin"
                ):

                    raise RuntimeError(
                        "Invalid delivery claim token collation."
                    )

    print(
        "Notification lifecycle columns validated"
    )


def validate_notification_relationship_records(cursor):
    """
    Validate existing notification relationships and delivery
    uniqueness before or after lifecycle schema changes.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Validate notification relationships
    # ----------------------------------------

    cursor.execute("""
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

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Orphaned notification records found. "
            "Manual review required."
        )

    cursor.execute("""
        SELECT COUNT(*)
        FROM notification_deliveries nd
        LEFT JOIN notifications n
          ON n.id = nd.notification_id
        WHERE n.id IS NULL
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Orphaned notification delivery records found. "
            "Manual review required."
        )

    # ----------------------------------------
    # Validate unique delivery channels
    # ----------------------------------------

    cursor.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT notification_id, channel
            FROM notification_deliveries
            GROUP BY notification_id, channel
            HAVING COUNT(*) > 1
        ) AS duplicate_deliveries
    """)

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Duplicate notification deliveries found. "
            "Manual review required."
        )


def validate_notification_delivery_records(cursor):
    """
    Validate existing notification and delivery records
    before installing lifecycle constraints.

    Historical records must be preserved.
    """

    validate_migration_database(cursor)

    for table_name, constraints in (
        NOTIFICATION_DELIVERY_CONSTRAINTS.items()
    ):

        for constraint_name, clause in constraints.items():

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM `{table_name}`
                WHERE ({clause}) IS NOT TRUE
            """)

            invalid_count = cursor.fetchone()[0]

            if invalid_count:

                raise RuntimeError(
                    f"{table_name} contains "
                    f"{invalid_count} records incompatible "
                    f"with {constraint_name}. "
                    f"Manual review required."
                )

    cursor.execute("""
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

    if cursor.fetchone()[0]:

        raise RuntimeError(
            "Invalid notification delivery statuses "
            "or channels found."
        )

    validate_notification_relationship_records(cursor)

    print("Notification lifecycle records validated")


def get_notification_index_columns(
    cursor,
    table_name,
    index_name
):
    """
    Retrieve and validate notification index metadata.

    Missing indexes return an empty tuple.
    Incompatible indexes require manual review.
    """

    validate_migration_database(cursor)

    if index_name not in (
        NOTIFICATION_DELIVERY_INDEXES.get(
            table_name,
            {}
        )
    ):

        raise ValueError(
            "Invalid notification index."
        )

    cursor.execute("""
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

    rows = cursor.fetchall()

    if any(
        row[1] != 1
        or row[2] is not None
        or row[3].upper() != "BTREE"
        or row[4] != "YES"
        or row[5] != "A"
        for row in rows
    ):

        raise RuntimeError(
            f"Incompatible notification index: "
            f"{table_name}.{index_name}"
        )

    return tuple(
        row[0]
        for row in rows
    )


def update_notification_delivery_indexes(cursor):
    """
    Install notification lifecycle indexes.

    Replace only recognized legacy index definitions.
    Unexpected definitions require manual review.
    """

    validate_migration_database(cursor)

    for table_name, indexes in (
        NOTIFICATION_DELIVERY_INDEXES.items()
    ):

        for index_name, expected_columns in indexes.items():

            actual_columns = (
                get_notification_index_columns(
                    cursor,
                    table_name,
                    index_name
                )
            )

            column_list = ", ".join(
                f"`{column}`"
                for column in expected_columns
            )

            if not actual_columns:

                cursor.execute(f"""
                    ALTER TABLE `{table_name}`
                    ADD INDEX `{index_name}` (
                        {column_list}
                    )
                """)

                print(
                    f"Added notification index: "
                    f"{table_name}.{index_name}"
                )

                continue

            if actual_columns == expected_columns:

                continue

            legacy_columns = (
                LEGACY_NOTIFICATION_INDEXES.get(
                    (
                        table_name,
                        index_name
                    )
                )
            )

            if actual_columns != legacy_columns:

                raise RuntimeError(
                    f"Unrecognized notification index: "
                    f"{table_name}.{index_name}"
                )

            cursor.execute(f"""
                ALTER TABLE `{table_name}`
                DROP INDEX `{index_name}`,
                ADD INDEX `{index_name}` (
                    {column_list}
                )
            """)

            print(
                f"Updated notification index: "
                f"{table_name}.{index_name}"
            )


def validate_notification_delivery_structure(cursor):
    """
    Validate notification foundations, lifecycle columns,
    enforced CHECK constraints, indexes and existing records.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Validate foundational table structure
    # ----------------------------------------

    validate_notification_foundation(cursor)

    # ----------------------------------------
    # Validate lifecycle column definitions
    # ----------------------------------------

    validate_notification_delivery_columns(cursor)

    # ----------------------------------------
    # Validate enforced CHECK constraints
    # ----------------------------------------

    for table_name, constraints in (
        NOTIFICATION_DELIVERY_CONSTRAINTS.items()
    ):

        for constraint_name, clause in constraints.items():

            if not check_constraint_exists(
                cursor,
                table_name,
                constraint_name,
                clause,
                normalizer=(
                    normalize_notification_check_clause
                )
            ):

                raise RuntimeError(
                    f"Missing notification CHECK constraint: "
                    f"{table_name}.{constraint_name}"
                )

    # ----------------------------------------
    # Validate lifecycle indexes
    # ----------------------------------------

    for table_name, indexes in (
        NOTIFICATION_DELIVERY_INDEXES.items()
    ):

        for index_name, columns in indexes.items():

            actual_columns = (
                get_notification_index_columns(
                    cursor,
                    table_name,
                    index_name
                )
            )

            if actual_columns != columns:

                raise RuntimeError(
                    f"Missing or incompatible notification "
                    f"index: {table_name}.{index_name}"
                )

    # ----------------------------------------
    # Validate existing notification records
    # ----------------------------------------

    validate_notification_delivery_records(cursor)

    print(
        "Notification delivery lifecycle structure validated"
    )


def update_notification_delivery_lifecycle(cursor):
    """
    Improve notification visibility and external delivery
    lifecycle management.

    Existing notification and delivery records are preserved.

    Run under the database setup lock with all application
    writers and notification workers stopped.

    MySQL DDL implicitly commits. The caller commits
    the migration record after successful validation.
    """

    validate_migration_database(cursor)

    # ----------------------------------------
    # Validate existing notification foundations
    # ----------------------------------------

    validate_notification_foundation(cursor)

    # ----------------------------------------
    # Check migration history
    # ----------------------------------------

    if migration_exists(
        cursor,
        NOTIFICATION_DELIVERY_MIGRATION
    ):

        validate_notification_delivery_structure(cursor)

        print(
            "Notification delivery lifecycle migration "
            "already completed"
        )

        return

    # ----------------------------------------
    # Validate existing records and metadata
    # ----------------------------------------

    validate_notification_relationship_records(cursor)

    for table_name, constraints in (
        NOTIFICATION_DELIVERY_CONSTRAINTS.items()
    ):

        for constraint_name, clause in constraints.items():

            check_constraint_exists(
                cursor,
                table_name,
                constraint_name,
                clause,
                normalizer=(
                    normalize_notification_check_clause
                )
            )

    for table_name, indexes in (
        NOTIFICATION_DELIVERY_INDEXES.items()
    ):

        for index_name, columns in indexes.items():

            actual_columns = get_notification_index_columns(
                cursor,
                table_name,
                index_name
            )

            legacy_columns = LEGACY_NOTIFICATION_INDEXES.get(
                (table_name, index_name)
            )

            if actual_columns and actual_columns not in (
                columns,
                legacy_columns
            ):

                raise RuntimeError(
                    f"Unrecognized notification index: "
                    f"{table_name}.{index_name}"
                )

    # ----------------------------------------
    # Add missing lifecycle columns
    # ----------------------------------------

    for table_name, columns in (
        NOTIFICATION_DELIVERY_COLUMNS.items()
    ):

        add_missing_columns(
            cursor,
            table_name,
            columns
        )

    # ----------------------------------------
    # Expand delivery status enumeration
    # ----------------------------------------

    update_notification_delivery_status(cursor)

    # ----------------------------------------
    # Validate columns and existing records
    # ----------------------------------------

    validate_notification_delivery_columns(cursor)

    validate_notification_delivery_records(cursor)

    # ----------------------------------------
    # Install missing CHECK constraints
    # ----------------------------------------

    for table_name, constraints in (
        NOTIFICATION_DELIVERY_CONSTRAINTS.items()
    ):

        for constraint_name, clause in constraints.items():

            if not check_constraint_exists(
                cursor,
                table_name,
                constraint_name,
                clause,
                normalizer=(
                    normalize_notification_check_clause
                )
            ):

                cursor.execute(f"""
                    ALTER TABLE `{table_name}`
                    ADD CONSTRAINT `{constraint_name}`
                    CHECK ({clause})
                """)

                print(
                    f"Added notification CHECK constraint: "
                    f"{table_name}.{constraint_name}"
                )

    # ----------------------------------------
    # Install and update indexes
    # ----------------------------------------

    update_notification_delivery_indexes(cursor)

    # ----------------------------------------
    # Validate completed migration
    # ----------------------------------------

    validate_notification_delivery_structure(cursor)

    # ----------------------------------------
    # Record completed migration
    # ----------------------------------------

    record_migration(
        cursor,
        NOTIFICATION_DELIVERY_MIGRATION
    )

    print(
        "Notification delivery lifecycle migration completed"
    )

# ============================================================
# ACCOUNT TABLE MIGRATION COORDINATOR
# ============================================================

def update_account_tables(cursor):
    """
    Run account-related schema migrations.

    Each migration checks the existing database structure
    before attempting to modify it.
    """

    validate_migration_database(cursor)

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

    # ----------------------------------------
    # Account application requested roles
    # ----------------------------------------

    update_account_applications_table(cursor)

    # ----------------------------------------
    # Notification channel support
    # ----------------------------------------

    update_notification_channels(cursor)

    # ----------------------------------------
    # Token lifecycle support
    # ----------------------------------------

    update_token_lifecycle(cursor)

    # ----------------------------------------
    # Notification delivery lifecycle support
    # ----------------------------------------

    update_notification_delivery_lifecycle(cursor)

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

    validate_migration_database(cursor)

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

    validate_migration_database(cursor)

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

        validate_migration_database(cursor)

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

        # account_seed.sql must operate on the currently
        # selected database.
        #
        # Do not include USE, CREATE DATABASE, DDL,
        # COMMIT or ROLLBACK statements in this file.

        cursor.execute(sql)

        # Consume remaining SQL statement results.
        # Errors from subsequent statements must propagate.

        while cursor.nextset():
            pass

        validate_migration_database(cursor)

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

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM `user_roles` ur
            JOIN `roles` r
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
# PERSON ACCESS PERMISSION MIGRATION
# ============================================================

def update_person_access_permissions(cursor):
    """Apply baseline grants once, after seeding, under the setup lock.

    Caller must stop application writers and commit on success or roll
    back on failure. No DDL or internal commits are performed.
    """
    validate_migration_database(cursor)
    if not migration_exists(cursor, ACCOUNT_SEED_MIGRATION):
        raise RuntimeError("Account seed must be completed first.")
    if migration_exists(cursor, PERSON_ACCESS_MIGRATION):
        print("Person access permission migration already completed")
        return False

    cursor.execute("""
        SELECT table_name, engine FROM information_schema.tables
        WHERE table_schema = %s
    """, (DATABASE_NAME,))
    engines = dict(cursor.fetchall())
    for table in ("roles", "permissions", "role_permissions", "users",
                  "user_roles", "schema_migrations"):
        if (engines.get(table) or "").upper() != "INNODB":
            raise RuntimeError(f"Person access migration requires InnoDB: {table}")

    grants = (
        ("Volunteer", "attendees.create"),
        ("Donor", "attendees.view_own"),
        ("Attendee", "donors.view_own"),
    )
    changed_roles = set()
    for role_name, permission_name in grants:
        cursor.execute("""
            SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
            WHERE r.name = %s AND p.name = %s
        """, (role_name, permission_name))
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"Missing role or permission: {role_name}, {permission_name}")
        role_id, permission_id = row
        cursor.execute("""
            SELECT role_id FROM role_permissions
            WHERE role_id = %s AND permission_id = %s FOR UPDATE
        """, (role_id, permission_id))
        if cursor.fetchone() is None:
            cursor.execute("""
                INSERT INTO role_permissions (role_id, permission_id)
                VALUES (%s, %s)
            """, (role_id, permission_id))
            changed_roles.add(role_id)

    if changed_roles:
        ids = tuple(sorted(changed_roles))
        placeholders = ", ".join(["%s"] * len(ids))
        cursor.execute(f"""
            UPDATE users SET session_version = session_version + 1
            WHERE id IN (SELECT user_id FROM user_roles
                         WHERE role_id IN ({placeholders}))
        """, ids)

    record_migration(cursor, PERSON_ACCESS_MIGRATION)
    print("Person access permission migration completed")
    return True


# ============================================================
# ATTENDEE PROFILE FIELD MIGRATION
# ============================================================

_ATTENDEE_PROFILE_COLUMNS = {
    "name": ("varchar(150)", "YES", None, "VARCHAR(150) NULL"),
    "volunteer_interest": ("tinyint(1)", "NO", "0", "BOOLEAN NOT NULL DEFAULT FALSE"),
    "first_shared_at": ("date", "YES", None, "DATE NULL"),
}


def _get_attendee_profile_columns(cursor):
    validate_migration_database(cursor)
    cursor.execute("""
        SELECT column_name, column_type, is_nullable, column_default, extra
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = 'attendees'
    """, (DATABASE_NAME,))
    return {row[0]: row[1:] for row in cursor.fetchall()}


def _validate_attendee_profile_column(name, actual):
    kind, nullable, default, _ = _ATTENDEE_PROFILE_COLUMNS[name]
    if actual is None or (
        actual[0].lower(), actual[1],
        None if actual[2] is None else str(actual[2]), actual[3]
    ) != (kind, nullable, default, ""):
        raise RuntimeError(
            f"Incompatible or missing attendees.{name} definition. "
            "Manual review required."
        )


def validate_attendee_profile_structure(cursor):
    columns = _get_attendee_profile_columns(cursor)
    for name in _ATTENDEE_PROFILE_COLUMNS:
        _validate_attendee_profile_column(name, columns.get(name))
    print("Attendee profile structure validated")


def update_attendee_profile_fields(cursor):
    """Add missing fields under the setup lock with writers stopped.

    MySQL DDL implicitly commits. A retry validates existing columns and
    adds only missing ones. The caller commits the migration marker.
    """
    validate_migration_database(cursor)
    if migration_exists(cursor, ATTENDEE_PROFILE_MIGRATION):
        validate_attendee_profile_structure(cursor)
        print("Attendee profile migration already completed")
        return False

    columns = _get_attendee_profile_columns(cursor)
    if not columns:
        raise RuntimeError("Attendees table missing.")
    additions = []
    for name, (_, _, _, definition) in _ATTENDEE_PROFILE_COLUMNS.items():
        if name in columns:
            _validate_attendee_profile_column(name, columns[name])
        else:
            additions.append(f"ADD COLUMN `{name}` {definition}")
    if additions:
        cursor.execute(
            f"ALTER TABLE `{DATABASE_NAME}`.`attendees` " + ", ".join(additions)
        )
    validate_attendee_profile_structure(cursor)
    record_migration(cursor, ATTENDEE_PROFILE_MIGRATION)
    print("Attendee profile migration completed")
    return True


# ============================================================
# INDIVIDUAL EVENT SUBSCRIPTION MIGRATION
# ============================================================


def validate_event_subscription_structure(cursor):

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT engine
        FROM information_schema.tables
        WHERE table_schema = %s
          AND table_name = 'user_event_subscriptions'
    """, (DATABASE_NAME,))

    if cursor.fetchone() != ('InnoDB',):
        raise RuntimeError(
            "Event subscriptions must use InnoDB."
        )

    cursor.execute("""
        SELECT
            column_name,
            column_type,
            is_nullable,
            column_default,
            extra
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = 'user_event_subscriptions'
    """, (DATABASE_NAME,))

    columns = {
        row[0]: row[1:]
        for row in cursor.fetchall()
    }

    expected = {
        'user_id': (
            'int', None, ''
        ),
        'event_id': (
            'int', None, ''
        ),
        'notify_enabled': (
            'tinyint(1)', None, ''
        ),
        'created_at': (
            'datetime',
            'CURRENT_TIMESTAMP',
            'default_generated'
        ),
        'updated_at': (
            'datetime',
            'CURRENT_TIMESTAMP',
            'default_generated on update current_timestamp'
        ),
    }

    for name, (kind, default, extra) in expected.items():

        row = columns.get(name)

        if row is None:
            raise RuntimeError(
                f"Missing event subscription column: {name}"
            )

        actual_kind, nullable, actual_default, actual_extra = row

        actual_kind = (
            actual_kind.lower()
            .replace('int(11)', 'int')
        )

        actual_extra = (
            actual_extra.lower()
            .replace('()', '')
            .replace('default_generated', '')
            .strip()
        )

        extra = (
            extra.replace('default_generated', '')
            .strip()
        )

        actual_default = (
            None
            if actual_default is None
            else str(actual_default).upper().replace('()', '')
        )

        if (
            actual_kind,
            nullable,
            actual_default,
            actual_extra
        ) != (
            kind,
            'NO',
            default,
            extra
        ):
            raise RuntimeError(
                f"Incompatible event subscription column: {name}"
            )

    # Validate the composite primary key.

    cursor.execute("""
        SELECT column_name
        FROM information_schema.key_column_usage
        WHERE table_schema = %s
          AND table_name = 'user_event_subscriptions'
          AND constraint_name = 'PRIMARY'
        ORDER BY ordinal_position
    """, (DATABASE_NAME,))

    if cursor.fetchall() != [
        ('user_id',),
        ('event_id',)
    ]:
        raise RuntimeError(
            "Incompatible event subscription primary key."
        )

    # Validate foreign key relationships.

    for column, table in (
        ('user_id', 'users'),
        ('event_id', 'events')
    ):

        if not foreign_key_exists(
            cursor,
            'user_event_subscriptions',
            column,
            table,
            'id',
            'CASCADE'
        ):
            raise RuntimeError(
                f"Missing event subscription foreign key: {column}"
            )

    # Validate the enforced Boolean constraint.

    cursor.execute("""
        SELECT
            tc.enforced,
            cc.check_clause
        FROM information_schema.table_constraints tc
        JOIN information_schema.check_constraints cc
          ON cc.constraint_schema = tc.constraint_schema
         AND cc.constraint_name = tc.constraint_name
        WHERE tc.table_schema = %s
          AND tc.table_name = 'user_event_subscriptions'
          AND tc.constraint_name = 'chk_event_subscription_enabled'
          AND tc.constraint_type = 'CHECK'
    """, (DATABASE_NAME,))

    check = cursor.fetchone()

    if (
        check is None
        or check[0] != 'YES'
        or re.sub(
            r'[\s`()]',
            '',
            check[1].lower()
        ) != 'notify_enabledin0,1'
    ):
        raise RuntimeError(
            "Incompatible event subscription Boolean constraint."
        )

    # Validate existing subscription records.

    cursor.execute("""
        SELECT COUNT(*)
        FROM user_event_subscriptions
        WHERE notify_enabled NOT IN (0, 1)
    """)

    if cursor.fetchone()[0]:
        raise RuntimeError(
            "Invalid event subscription records."
        )

    print("Event subscription structure validated")


def update_event_subscriptions(cursor):
    """
    Non-destructive, repeatable migration.
    The caller commits the migration marker.
    """

    validate_migration_database(cursor)

    if migration_exists(
        cursor,
        EVENT_SUBSCRIPTION_MIGRATION
    ):

        validate_event_subscription_structure(cursor)

        return False

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_event_subscriptions (
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            notify_enabled BOOLEAN NOT NULL,

            created_at DATETIME NOT NULL
                DEFAULT CURRENT_TIMESTAMP,

            updated_at DATETIME NOT NULL
                DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP,

            PRIMARY KEY (user_id, event_id),

            CONSTRAINT fk_event_subscription_user
                FOREIGN KEY (user_id)
                REFERENCES users(id)
                ON DELETE CASCADE,

            CONSTRAINT fk_event_subscription_event
                FOREIGN KEY (event_id)
                REFERENCES events(id)
                ON DELETE CASCADE,

            CONSTRAINT chk_event_subscription_enabled
                CHECK (notify_enabled IN (0, 1))
        ) ENGINE=InnoDB
    """)

    validate_event_subscription_structure(cursor)

    record_migration(
        cursor,
        EVENT_SUBSCRIPTION_MIGRATION
    )

    return True


# ============================================================
# END OF DATABASE MIGRATION FUNCTIONS
# ============================================================

# ORGANIZATION SETTINGS MIGRATION

ORGANIZATION_SETTINGS_MIGRATION = "014_organization_settings"


def validate_organization_settings_structure(cursor):

    validate_migration_database(cursor)
    cursor.execute("""
        SELECT column_name, column_type, is_nullable, column_key
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = 'organization_settings'
    """, (DATABASE_NAME,))

    columns = {row[0]: row[1:] for row in cursor.fetchall()}

    expected = {
        "id": ("int", "NO"),
        "support_email": ("varchar(255)", "YES"),
        "support_phone": ("varchar(30)", "YES"),
        "updated_by": ("int", "YES"),
        "updated_at": ("datetime", "NO")
    }

    for name, definition in expected.items():

        if columns.get(name, ())[:2] != definition:

            raise RuntimeError(f"Invalid organization settings column: {name}")

    if [name for name, row in columns.items() if row[2] == "PRI"] != ["id"]:

        raise RuntimeError("Invalid organization settings primary key.")

    if not foreign_key_exists(cursor, "organization_settings", "updated_by", "users"):

        raise RuntimeError("Missing organization settings foreign key.")
    cursor.execute("""
        SELECT tc.constraint_name, tc.enforced, cc.check_clause
        FROM information_schema.table_constraints tc
        JOIN information_schema.check_constraints cc
          ON cc.constraint_schema = tc.constraint_schema
         AND cc.constraint_name = tc.constraint_name
        WHERE tc.table_schema = %s AND tc.table_name = 'organization_settings'
          AND tc.constraint_type = 'CHECK'
    """, (DATABASE_NAME,))

    checks = {name: re.sub(r"[\s`()]+", "", clause.lower())
              for name, enforced, clause in cursor.fetchall() if enforced == "YES"}

    if checks.get("chk_organization_singleton") != "id=1":

        raise RuntimeError("Missing enforced organization singleton check.")

    if checks.get("chk_organization_contact") != (
        "support_emailisnotnullandchar_lengthtrimsupport_email>0"
        "orsupport_phoneisnotnullandchar_lengthtrimsupport_phone>0"
    ):

        raise RuntimeError("Invalid organization contact check.")

    cursor.execute("SELECT id, support_email, support_phone FROM organization_settings")

    rows = cursor.fetchall()

    if len(rows) != 1 or rows[0][0] != 1 or not any(
        value and value.strip() for value in rows[0][1:]
    ):

        raise RuntimeError("Invalid organization settings record.")
    cursor.execute("""
        SELECT module, contributor_assignable FROM permissions
        WHERE name = 'organization.manage_settings'
    """)

    if cursor.fetchone() != ("Administration", 0):

        raise RuntimeError("Invalid organization settings permission.")
    cursor.execute("""
        SELECT r.name FROM role_permissions rp
        JOIN roles r ON r.id = rp.role_id
        JOIN permissions p ON p.id = rp.permission_id
        WHERE p.name = 'organization.manage_settings'
    """)

    if cursor.fetchall() != [("Admin",)]:

        raise RuntimeError("Organization settings permission must belong to Admin only.")


def update_organization_settings(cursor):
    """Run after schema creation and account seeding; caller commits."""

    validate_migration_database(cursor)

    if not migration_exists(cursor, ACCOUNT_SEED_MIGRATION):

        raise RuntimeError("Account seed must be completed first.")
    cursor.execute("""
        SELECT table_name, engine FROM information_schema.tables
        WHERE table_schema = %s
    """, (DATABASE_NAME,))

    engines = dict(cursor.fetchall())

    for table in ("organization_settings", "roles", "permissions",
                  "role_permissions", "users", "user_roles", "schema_migrations"):

        if (engines.get(table) or "").upper() != "INNODB":

            raise RuntimeError(f"Organization settings requires InnoDB: {table}")

    if migration_exists(cursor, ORGANIZATION_SETTINGS_MIGRATION):

        validate_organization_settings_structure(cursor)

        return False

    cursor.execute("SELECT id FROM roles WHERE name = 'Admin' FOR UPDATE")

    admin = cursor.fetchone()

    if admin is None:

        raise RuntimeError("Admin role not found.")

    cursor.execute("SELECT id FROM organization_settings FOR UPDATE")

    if cursor.fetchall():

        raise RuntimeError("Unexpected organization settings before migration.")
    cursor.execute("""
        INSERT INTO organization_settings (id, support_email)
        VALUES (1, 'support@acm.example.invalid')
    """)
    cursor.execute("""
        INSERT INTO permissions (name, module, description, contributor_assignable)
        VALUES ('organization.manage_settings', 'Administration',
                'Manage organization-wide settings and public contact information.', FALSE)
    """)

    permission_id = cursor.lastrowid
    cursor.execute("""
        INSERT INTO role_permissions (role_id, permission_id) VALUES (%s, %s)
    """, (admin[0], permission_id))
    cursor.execute("""
        UPDATE users SET session_version = session_version + 1
        WHERE id IN (SELECT user_id FROM user_roles WHERE role_id = %s)
    """, (admin[0],))

    validate_organization_settings_structure(cursor)

    record_migration(cursor, ORGANIZATION_SETTINGS_MIGRATION)

    return True


# SUPPORT AVAILABILITY MIGRATION

SUPPORT_AVAILABILITY_MIGRATION = "015_support_availability"


def validate_support_availability_structure(cursor):

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT column_name, column_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = 'organization_settings'
    """, (DATABASE_NAME,))

    columns = {row[0]: row[1:] for row in cursor.fetchall()}

    if columns.get("support_contact_visible") != ("tinyint(1)", "NO", "1"):

        raise RuntimeError("Invalid support visibility column.")

    if columns.get("support_status") != (
        "enum('Available','Temporarily Down','Unavailable')", "NO", "Available"
    ):

        raise RuntimeError("Invalid support status column.")

    cursor.execute("""
        SELECT support_contact_visible, support_status
        FROM organization_settings WHERE id = 1
    """)

    row = cursor.fetchone()

    if row is None or row[0] not in (0, 1) or row[1] not in (
        "Available", "Temporarily Down", "Unavailable"
    ):

        raise RuntimeError("Invalid support availability settings.")


def update_support_availability(cursor):

    validate_migration_database(cursor)

    if not migration_exists(cursor, ORGANIZATION_SETTINGS_MIGRATION):

        raise RuntimeError("Organization settings migration must be completed first.")

    if migration_exists(cursor, SUPPORT_AVAILABILITY_MIGRATION):

        validate_support_availability_structure(cursor)

        return False

    if not column_exists(cursor, "organization_settings", "support_contact_visible"):

        cursor.execute("""
            ALTER TABLE organization_settings
            ADD COLUMN support_contact_visible BOOLEAN NOT NULL DEFAULT TRUE
        """)

    if not column_exists(cursor, "organization_settings", "support_status"):

        cursor.execute("""
            ALTER TABLE organization_settings
            ADD COLUMN support_status ENUM('Available', 'Temporarily Down', 'Unavailable')
                NOT NULL DEFAULT 'Available'
        """)

    validate_support_availability_structure(cursor)

    record_migration(cursor, SUPPORT_AVAILABILITY_MIGRATION)

    return True
