
import os
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv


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
        run_sql_file(cursor, "schema.sql")
        run_sql_file(cursor, "event_schema.sql")
        run_sql_file(cursor, "donor_schema.sql")

        conn.commit()

        print("Database setup completed successfully!")

    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    setup_database()
