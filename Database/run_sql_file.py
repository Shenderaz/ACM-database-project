
def update_events_table(cursor):
    # Columns expected by the Event model
    required_columns = {
        "event_budget": "DECIMAL(10,2) NOT NULL DEFAULT 0.00",
        "volunteers_needed": "INT NOT NULL DEFAULT 0",
        "volunteer_hours": "INT NOT NULL DEFAULT 0",
        "impact": "TEXT NULL",
        "money_donated": "DECIMAL(10,2) NOT NULL DEFAULT 0.00",
        "current_budget": "DECIMAL(10,2) NOT NULL DEFAULT 0.00",
        "current_costs": "DECIMAL(10,2) NOT NULL DEFAULT 0.00",
        "total_donation_count": "INT NOT NULL DEFAULT 0",
        "dietary_restrictions": "TEXT NULL",
        "food_preferences": "TEXT NULL"
    }

    # Get all existing columns from the events table
    cursor.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
    """, ("acm_database", "events"))

    existing_columns = {
        row[0] for row in cursor.fetchall()
    }

    # Add only columns that are missing
    for column_name, column_definition in required_columns.items():
        if column_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE `acm_database`.`events` "
                f"ADD COLUMN `{column_name}` {column_definition}"
            )

            print(f"Added missing column: {column_name}")
        else:
            print(f"Column already exists: {column_name}")


def update_inventory_tables(cursor):
    database_name = "acm_database"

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

    cursor.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
    """, (database_name, "inventory"))

    existing_columns = {
        row[0] for row in cursor.fetchall()
    }

    for column_name, column_definition in required_inventory_columns.items():
        if column_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE `{database_name}`.`inventory` "
                f"ADD COLUMN `{column_name}` {column_definition}"
            )

            print(f"Added inventory column: {column_name}")
        else:
            print(f"Inventory column already exists: {column_name}")

    # ----------------------------------------
    # Allow custom inventory categories
    # ----------------------------------------

    cursor.execute("""
        SELECT data_type, character_maximum_length
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = %s
    """, (database_name, "inventory", "category"))

    category_column = cursor.fetchone()

    if category_column:
        data_type, max_length = category_column

        if data_type.lower() != "varchar" or max_length != 100:
            cursor.execute("""
                ALTER TABLE `acm_database`.`inventory`
                MODIFY COLUMN category VARCHAR(100) NOT NULL
            """)

            print("Updated inventory.category to VARCHAR(100)")
        else:
            print("Inventory category already supports custom values")

    # ----------------------------------------
    # Make date_received optional
    # ----------------------------------------

    cursor.execute("""
        SELECT is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
          AND column_name = %s
    """, (database_name, "inventory", "date_received"))

    date_column = cursor.fetchone()

    if date_column and date_column[0] == "NO":
        cursor.execute("""
            ALTER TABLE `acm_database`.`inventory`
            MODIFY COLUMN date_received DATE NULL
        """)

        print("Updated inventory.date_received to allow NULL")
    else:
        print("Inventory date_received already allows NULL")

    # ----------------------------------------
    # Inventory categories table
    # ----------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS inventory_categories (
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
        INSERT IGNORE INTO inventory_categories (name)
        VALUES (%s)
    """, [(category,) for category in categories])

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

    cursor.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s
          AND table_name = %s
    """, (database_name, "event_inventory"))

    existing_columns = {
        row[0] for row in cursor.fetchall()
    }

    for column_name, column_definition in required_event_inventory_columns.items():
        if column_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE `{database_name}`.`event_inventory` "
                f"ADD COLUMN `{column_name}` {column_definition}"
            )

            print(f"Added event_inventory column: {column_name}")
        else:
            print(f"Event inventory column already exists: {column_name}")

    print("Inventory table updates completed")
