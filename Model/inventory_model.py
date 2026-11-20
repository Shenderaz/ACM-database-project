
from dataclasses import dataclass
from datetime import date
from Database.database import get_connection


@dataclass
class Inventory:
    item_code: str
    item_name: str
    category: str
    quantity: int
    item_condition: str
    date_received: date
    donor_id: int | None = None
    notes: str | None = None
    id: int | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT INTO inventory (
                    item_code,
                    donor_id,
                    item_name,
                    category,
                    quantity,
                    item_condition,
                    date_received,
                    notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                self.item_code,
                self.donor_id,
                self.item_name,
                self.category,
                self.quantity,
                self.item_condition,
                self.date_received,
                self.notes
            ))

            conn.commit()
            self.id = cursor.lastrowid

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_all(category=None, search="", sort="newest"):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = """
                SELECT
                    i.id,
                    i.item_code AS itemCode,
                    i.item_name AS itemName,
                    i.category,
                    i.quantity,
                    i.item_condition AS itemCondition,
                    i.date_received AS dateReceived,
                    i.notes,
                    i.donor_id AS donorId,
                    COALESCE(d.name, 'Anonymous') AS donorName
                FROM inventory i
                LEFT JOIN donors d
                    ON i.donor_id = d.id
                WHERE 1 = 1
            """

            params = []

            if category and category != "All Categories":
                query += " AND i.category = %s"
                params.append(category)

            if search:
                query += """
                    AND (
                        i.item_code LIKE %s
                        OR i.item_name LIKE %s
                        OR d.name LIKE %s
                    )
                """
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern])

            if sort == "oldest":
                query += " ORDER BY i.date_received ASC, i.id ASC"
            elif sort == "name":
                query += " ORDER BY i.item_name ASC"
            elif sort == "quantity":
                query += " ORDER BY i.quantity DESC"
            else:
                query += " ORDER BY i.date_received DESC, i.id DESC"

            cursor.execute(query, tuple(params))
            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(inventory_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    i.id,
                    i.item_code AS itemCode,
                    i.item_name AS itemName,
                    i.category,
                    i.quantity,
                    i.item_condition AS itemCondition,
                    i.date_received AS dateReceived,
                    i.notes,
                    i.donor_id AS donorId,
                    COALESCE(d.name, 'Anonymous') AS donorName
                FROM inventory i
                LEFT JOIN donors d
                    ON i.donor_id = d.id
                WHERE i.id = %s
            """, (inventory_id,))

            return cursor.fetchone()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_categories():
        return [
            "Clothing",
            "Books & Media",
            "Food",
            "Household",
            "Toys & Games"
        ]
