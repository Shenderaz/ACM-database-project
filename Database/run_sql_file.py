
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
