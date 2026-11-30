"""
One-time, idempotent migration from inventory.category VARCHAR to JSON arrays.
Run: python -m Logic.inventory_json_migration
Requires Database.database.get_connection() and existing inventory table.
Back up your database first. Do not run while Flask is accepting writes.

MySQL DDL implicitly commits and cannot be fully rolled back.
Database selection follows the configured application environment.
"""
from Database.database import get_connection
from Database.run_sql_file import validate_migration_database


def migrate_inventory_categories(cursor):

    validate_migration_database(cursor)

    cursor.execute("""
        SELECT DATA_TYPE FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'inventory'
          AND COLUMN_NAME = 'category'
    """)
    row = cursor.fetchone()
    if not row:
        raise RuntimeError("inventory.category column was not found")
    data_type = row[0].lower()
    if data_type == 'json':
        return False
    if data_type not in ('varchar', 'text', 'char'):
        raise RuntimeError(f"Unexpected category column type: {data_type}")

    # Add temporary JSON column, populate it, then swap columns.
    cursor.execute("SHOW COLUMNS FROM inventory LIKE 'category_json_migration'")
    if not cursor.fetchone():
        cursor.execute("ALTER TABLE inventory ADD COLUMN category_json_migration JSON NULL")
    cursor.execute("""
        UPDATE inventory
        SET category_json_migration = JSON_ARRAY(category)
        WHERE category_json_migration IS NULL
    """)
    cursor.execute("SELECT COUNT(*) FROM inventory WHERE category_json_migration IS NULL")
    if cursor.fetchone()[0]:
        raise RuntimeError(
            "Some inventory categories could not be converted"
        )

    cursor.execute("""
        ALTER TABLE inventory
        DROP COLUMN category,
        CHANGE COLUMN category_json_migration
            category JSON NOT NULL
    """)

    return True

def main():
    conn = get_connection()
    cursor = conn.cursor()
    try:
        changed = migrate_inventory_categories(cursor)
        conn.commit()
        print("Converted inventory categories to JSON arrays." if changed else "Inventory category is already JSON; no change needed.")
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


if __name__ == '__main__':
    main()
