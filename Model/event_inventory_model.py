from dataclasses import dataclass
from Model.user_model import User, user_cursor


@dataclass
class EventInventory:
    event_id: int
    inventory_id: int
    quantity_allocated: int = 0
    quantity_distributed: int = 0
    id: int | None = None

    def save(self, connection=None):
        User.validate_user_id(self.event_id)
        User.validate_user_id(self.inventory_id)

        if self.id is not None:
            User.validate_user_id(self.id)

        # Validate quantities
        if (
            type(self.quantity_allocated) is not int
            or type(self.quantity_distributed) is not int
            or self.quantity_allocated < 0
            or self.quantity_distributed < 0
            or self.quantity_allocated > 2147483647
            or self.quantity_distributed > self.quantity_allocated
        ):
            raise ValueError("Invalid inventory quantities")

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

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

            # Read current allocation records under locks,
            # even when a shared transaction has an older snapshot.
            cursor.execute("""
                SELECT id, event_id, quantity_allocated
                FROM event_inventory
                WHERE inventory_id = %s
                ORDER BY id
                FOR UPDATE
            """, (self.inventory_id,))

            allocations = cursor.fetchall()

            existing = None
            allocated_elsewhere = 0

            for allocation_id, event_id, quantity in allocations:

                if event_id == self.event_id:
                    existing = (allocation_id,)
                else:
                    allocated_elsewhere += quantity

            # If an ID is provided, verify that it belongs
            # to this event and inventory item.
            if self.id is not None:
                if existing is None or existing[0] != self.id:
                    raise ValueError(
                        "Allocation ID does not match "
                        "the event and inventory item"
                    )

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

                allocation_id = existing[0]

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

                allocation_id = cursor.lastrowid

        self.id = allocation_id

    @staticmethod
    def get_by_id(allocation_id, connection=None):
        User.validate_user_id(allocation_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:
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

    @staticmethod
    def get_by_event(event_id, connection=None):
        User.validate_user_id(event_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:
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

    @staticmethod
    def get_available_inventory(connection=None):
        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:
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
