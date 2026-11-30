from dataclasses import dataclass
from datetime import date

from Model.user_model import user_cursor


@dataclass
class Inventory:
    item_code: str
    item_name: str
    category: str
    quantity: int

    item_condition: str = "Good"
    date_received: date | None = None
    donor_id: int | None = None
    notes: str | None = None
    id: int | None = None

    inventory_type: str = "donated"
    stock_type: str | None = None

    @staticmethod
    def _validate_id(value):
        if type(value) is not int or not 1 <= value <= 2147483647:
            raise ValueError("ID must be a positive signed integer")

    # ---------------------------------------------
    # SAVE NEW INVENTORY ITEM
    # ---------------------------------------------

    def save(self, connection=None):
        if self.inventory_type not in ("donated", "general"):
            raise ValueError("Invalid inventory type")

        if self.inventory_type == "general":
            if self.stock_type not in ("reusable", "consumable"):
                raise ValueError(
                    "General supplies must be reusable or consumable"
                )
        else:
            self.stock_type = None

        if type(self.quantity) is not int or not 0 <= self.quantity <= 2147483647:
            raise ValueError("Quantity must be a nonnegative signed integer")

        if self.donor_id is not None:
            self._validate_id(self.donor_id)

        if self.item_condition not in (
            "New", "Good", "Fair", "Poor"
        ):
            raise ValueError("Invalid item condition")

        if self.inventory_type == "donated" and self.date_received is None:
            raise ValueError(
                "Date received is required for donated inventory"
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                INSERT INTO inventory (
                    item_code,
                    donor_id,
                    item_name,
                    category,
                    quantity,
                    item_condition,
                    date_received,
                    notes,
                    inventory_type,
                    stock_type
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
            """, (
                self.item_code,
                self.donor_id,
                self.item_name,
                self.category,
                self.quantity,
                self.item_condition,
                self.date_received,
                self.notes,
                self.inventory_type,
                self.stock_type
            ))

            inserted_id = cursor.lastrowid

        self.id = inserted_id

    # ---------------------------------------------
    # GET ALL INVENTORY ITEMS
    # ---------------------------------------------

    @staticmethod
    def get_all(
        category=None,
        search="",
        sort="newest",
        inventory_type=None,
        stock_type=None,
        connection=None
    ):
        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:
            query = """
                SELECT
                    i.id,
                    i.item_code,
                    i.item_name,
                    i.category,
                    i.quantity,
                    i.item_condition,
                    i.date_received,
                    i.notes,
                    i.donor_id,
                    i.inventory_type,
                    i.stock_type,
                    COALESCE(
                        d.fullname,
                        'Anonymous'
                    ) AS donor_name
                FROM inventory i
                LEFT JOIN donors d
                    ON i.donor_id = d.id
                WHERE 1 = 1
            """

            params = []

            if category and category != "All Categories":
                query += " AND i.category = %s"
                params.append(category)

            if inventory_type:
                query += " AND i.inventory_type = %s"
                params.append(inventory_type)

            if stock_type:
                query += " AND i.stock_type = %s"
                params.append(stock_type)

            if search:
                query += """
                    AND (
                        i.item_code LIKE %s
                        OR i.item_name LIKE %s
                        OR i.category LIKE %s
                        OR d.fullname LIKE %s
                        OR i.notes LIKE %s
                    )
                """

                pattern = f"%{search}%"

                params.extend([
                    pattern,
                    pattern,
                    pattern,
                    pattern,
                    pattern
                ])

            if sort == "oldest":
                query += """
                    ORDER BY
                        i.date_received ASC,
                        i.id ASC
                """

            elif sort == "name":
                query += """
                    ORDER BY i.item_name ASC
                """

            elif sort == "quantity":
                query += """
                    ORDER BY
                        i.quantity DESC,
                        i.id DESC
                """

            else:
                query += """
                    ORDER BY
                        i.date_received DESC,
                        i.id DESC
                """

            cursor.execute(query, tuple(params))

            return cursor.fetchall()

    # ---------------------------------------------
    # GET INVENTORY ITEM BY ID
    # ---------------------------------------------

    @staticmethod
    def get_by_id(inventory_id, connection=None):
        Inventory._validate_id(inventory_id)
        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:
            cursor.execute("""
                SELECT
                    i.id,
                    i.item_code,
                    i.item_name,
                    i.category,
                    i.quantity,
                    i.item_condition,
                    i.date_received,
                    i.notes,
                    i.donor_id,
                    i.inventory_type,
                    i.stock_type,
                    COALESCE(
                        d.fullname,
                        'Anonymous'
                    ) AS donor_name
                FROM inventory i
                LEFT JOIN donors d
                    ON i.donor_id = d.id
                WHERE i.id = %s
            """, (inventory_id,))

            return cursor.fetchone()

    # ---------------------------------------------
    # GET INVENTORY CATEGORIES
    # ---------------------------------------------

    @staticmethod
    def get_categories(connection=None):
        with user_cursor(
            connection=connection
        ) as cursor:
            cursor.execute("""
                SELECT name
                FROM inventory_categories
                ORDER BY
                    CASE
                        WHEN name = 'Other' THEN 1
                        ELSE 0
                    END,
                    name ASC
            """)

            return [
                row[0]
                for row in cursor.fetchall()
            ]

    # ---------------------------------------------
    # CREATE NEW INVENTORY CATEGORY
    # ---------------------------------------------

    @staticmethod
    def create_category(category_name, connection=None):
        category_name = str(category_name).strip()

        if not category_name:
            raise ValueError("Category name is required")

        if len(category_name) > 100:
            raise ValueError(
                "Category name cannot exceed 100 characters"
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                INSERT IGNORE INTO inventory_categories (name)
                VALUES (%s)
            """, (category_name,))


    # ---------------------------------------------
    # UPDATE EXISTING INVENTORY ITEM
    # ---------------------------------------------

    def update(self, connection=None):
        if self.id is None:
            raise ValueError("Inventory ID is required")

        self._validate_id(self.id)

        if self.inventory_type not in ("donated", "general"):
            raise ValueError("Invalid inventory type")

        if self.inventory_type == "general":
            if self.stock_type not in ("reusable", "consumable"):
                raise ValueError(
                    "General supplies must be reusable or consumable"
                )
        else:
            self.stock_type = None

        if type(self.quantity) is not int or not 0 <= self.quantity <= 2147483647:
            raise ValueError("Quantity must be a nonnegative signed integer")

        if self.donor_id is not None:
            self._validate_id(self.donor_id)

        if self.item_condition not in (
            "New", "Good", "Fair", "Poor"
        ):
            raise ValueError("Invalid item condition")

        if self.inventory_type == "donated" and self.date_received is None:
            raise ValueError(
                "Date received is required for donated inventory"
            )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                SELECT id
                FROM inventory
                WHERE id = %s
                FOR UPDATE
            """, (self.id,))

            if cursor.fetchone() is None:
                raise ValueError("Inventory item not found")

            cursor.execute("""
                SELECT id, quantity_allocated
                FROM event_inventory
                WHERE inventory_id = %s
                ORDER BY id
                FOR UPDATE
            """, (self.id,))

            allocated = sum(
                row[1] for row in cursor.fetchall()
            )

            if self.quantity < allocated:
                raise ValueError(
                    "Quantity cannot be less than existing event allocations"
                )

            cursor.execute("""
                UPDATE inventory
                SET
                    item_code = %s,
                    donor_id = %s,
                    item_name = %s,
                    category = %s,
                    quantity = %s,
                    item_condition = %s,
                    date_received = %s,
                    notes = %s,
                    inventory_type = %s,
                    stock_type = %s
                WHERE id = %s
            """, (
                self.item_code,
                self.donor_id,
                self.item_name,
                self.category,
                self.quantity,
                self.item_condition,
                self.date_received,
                self.notes,
                self.inventory_type,
                self.stock_type,
                self.id
            ))

    # ---------------------------------------------
    # DELETE INVENTORY ITEM
    # ---------------------------------------------

    @staticmethod
    def delete(inventory_id, connection=None):
        Inventory._validate_id(inventory_id)
        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                SELECT id
                FROM inventory
                WHERE id = %s
                FOR UPDATE
            """, (inventory_id,))

            if cursor.fetchone() is None:
                return False

            # Prevent accidental deletion of items
            # that have event inventory records.
            cursor.execute("""
                SELECT id
                FROM event_inventory
                WHERE inventory_id = %s
                ORDER BY id
                FOR UPDATE
            """, (inventory_id,))

            if cursor.fetchall():
                raise ValueError(
                    "Cannot delete an inventory item "
                    "that has event allocation records"
                )

            cursor.execute("""
                DELETE FROM inventory
                WHERE id = %s
            """, (inventory_id,))

            deleted = cursor.rowcount > 0


            return deleted
