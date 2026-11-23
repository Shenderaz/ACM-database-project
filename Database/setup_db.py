
import os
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

        # Add missing columns to existing events table
        update_events_table(cursor)
        conn.commit()

        # Add missing inventory columns, enable custom categories, and update event inventory tracking
        update_inventory_tables(cursor)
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
