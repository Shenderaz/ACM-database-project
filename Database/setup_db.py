
import os
import json
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

from Database.run_sql_file import (
    update_events_table,
    update_inventory_tables
)


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
SCHEMA_DIR = BASE_DIR / "schema"

load_dotenv(PROJECT_DIR / ".env")


def run_sql_file(cursor, filename):
    file_path = SCHEMA_DIR / filename

    sql = file_path.read_text(encoding="utf-8")

    # Execute all SQL statements in the file
    cursor.execute(sql)

    # Consume results from each statement
    while cursor.nextset():
        pass

    print(f"Executed {filename}")


def migrate_inventory_categories_to_json(cursor):
    """
    Convert existing inventory categories from VARCHAR
    strings into JSON arrays.

    Safe to run again after conversion.
    """

    cursor.execute("SHOW COLUMNS FROM inventory LIKE 'category'")
    column = cursor.fetchone()

    if column is None:
        raise RuntimeError("Inventory category column not found")

    column_type = column[1].lower()

    if column_type == "json":
        print("Inventory category is already JSON")
        return

    # Read existing inventory categories
    cursor.execute("SELECT id, category FROM inventory")
    records = cursor.fetchall()

    for inventory_id, category in records:
        try:
            parsed = json.loads(category)

            if isinstance(parsed, list):
                categories = parsed
            elif isinstance(parsed, str):
                categories = [parsed]
            else:
                categories = []

        except (ValueError, TypeError):
            categories = [category] if category else []

        # Convert category to JSON array
        cursor.execute(
            """
            UPDATE inventory
            SET category = %s
            WHERE id = %s
            """,
            (json.dumps(categories), inventory_id)
        )

    # Change column type to JSON
    cursor.execute(
        """
        ALTER TABLE inventory
        MODIFY COLUMN category JSON NOT NULL
        """
    )

    print("Inventory categories converted to JSON successfully")


def setup_database():
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", 3306)),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD")
    )

    cursor = conn.cursor()

    try:
        # Create database and missing tables
        run_sql_file(cursor, "schema.sql")
        conn.commit()

        # Select the application database
        cursor.execute("USE `acm_database`")

        # Update existing events table
        update_events_table(cursor)
        conn.commit()

        # Update existing inventory tables
        update_inventory_tables(cursor)
        conn.commit()

        # Convert inventory categories to JSON
        migrate_inventory_categories_to_json(cursor)
        conn.commit()

        print("Database setup completed successfully!")

    except Exception:
        conn.rollback()
        raise

    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    setup_database()
