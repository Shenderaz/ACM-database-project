
from dataclasses import dataclass
from Database.database import get_connection


@dataclass
class EventInventory:
    event_id: int
    inventory_id: int
    quantity_allocated: int = 0
    quantity_distributed: int = 0
    id: int | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            # Validate quantities
            if (
                self.quantity_allocated < 0
                or self.quantity_distributed < 0
                or self.quantity_distributed > self.quantity_allocated
            ):
                raise ValueError("Invalid inventory quantities")

            # Lock the inventory item to prevent
            # simultaneous over-allocation
            cursor.execute("""
                SELECT quantity
                FROM inventory
                WHERE id = %s
                FOR UPDATE
            """, (self.inventory_id,))

            item = cursor.fetchone()

            if item is None:
                raise ValueError("Inventory item not found")

            # Check whether an allocation already exists
            # for this event and inventory item.
            cursor.execute("""
                SELECT id
                FROM event_inventory
                WHERE event_id = %s
                  AND inventory_id = %s
            """, (
                self.event_id,
                self.inventory_id
            ))

            existing = cursor.fetchone()

            # If an ID is provided, verify that it belongs
            # to this event and inventory item.
            if self.id is not None:
                if existing is None or existing[0] != self.id:
                    raise ValueError(
                        "Allocation ID does not match "
                        "the event and inventory item"
                    )

            # Calculate total quantity already allocated
            # to OTHER events, excluding the record
            # being updated.
            if existing is not None:
                cursor.execute("""
                    SELECT COALESCE(
                        SUM(quantity_allocated), 0
                    )
                    FROM event_inventory
                    WHERE inventory_id = %s
                      AND id != %s
                """, (
                    self.inventory_id,
                    existing[0]
                ))
            else:
                cursor.execute("""
                    SELECT COALESCE(
                        SUM(quantity_allocated), 0
                    )
                    FROM event_inventory
                    WHERE inventory_id = %s
                """, (self.inventory_id,))

            allocated_elsewhere = cursor.fetchone()[0]

            available = item[0] - allocated_elsewhere

            if self.quantity_allocated > available:
                raise ValueError(
                    "Allocation exceeds available inventory"
                )

            if existing is not None:
                # Update the existing allocation
                cursor.execute("""
                    UPDATE event_inventory
                    SET quantity_allocated = %s,
                        quantity_distributed = %s
                    WHERE id = %s
                """, (
                    self.quantity_allocated,
                    self.quantity_distributed,
                    existing[0]
                ))

                self.id = existing[0]

            else:
                # Create a new allocation
                cursor.execute("""
                    INSERT INTO event_inventory (
                        event_id,
                        inventory_id,
                        quantity_allocated,
                        quantity_distributed
                    )
                    VALUES (%s, %s, %s, %s)
                """, (
                    self.event_id,
                    self.inventory_id,
                    self.quantity_allocated,
                    self.quantity_distributed
                ))

                self.id = cursor.lastrowid

            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(allocation_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    ei.id,
                    ei.event_id AS eventId,
                    ei.inventory_id AS inventoryId,
                    i.item_code AS itemCode,
                    i.item_name AS itemName,
                    i.category,
                    ei.quantity_allocated AS quantityAllocated,
                    ei.quantity_distributed AS quantityDistributed
                FROM event_inventory ei
                JOIN inventory i
                    ON ei.inventory_id = i.id
                WHERE ei.id = %s
            """, (allocation_id,))

            return cursor.fetchone()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_event(event_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    ei.id,
                    ei.event_id AS eventId,
                    ei.inventory_id AS inventoryId,
                    i.item_code AS itemCode,
                    i.item_name AS itemName,
                    i.category,
                    ei.quantity_allocated AS quantityAllocated,
                    ei.quantity_distributed AS quantityDistributed
                FROM event_inventory ei
                JOIN inventory i
                    ON ei.inventory_id = i.id
                WHERE ei.event_id = %s
                ORDER BY i.item_name ASC
            """, (event_id,))

            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_available_inventory():
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    i.id,
                    i.item_code AS itemCode,
                    i.item_name AS itemName,
                    i.category,
                    i.quantity AS totalReceived,

                    COALESCE(
                        SUM(ei.quantity_allocated), 0
                    ) AS totalAllocated,

                    i.quantity - COALESCE(
                        SUM(ei.quantity_allocated), 0
                    ) AS availableQuantity

                FROM inventory i

                LEFT JOIN event_inventory ei
                    ON i.id = ei.inventory_id

                GROUP BY
                    i.id,
                    i.item_code,
                    i.item_name,
                    i.category,
                    i.quantity

                ORDER BY i.item_name ASC
            """)

            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()
