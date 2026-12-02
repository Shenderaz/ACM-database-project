import secrets
import unittest

from Database.database import (
    get_connection,
    get_database_config,
    is_test_mode,
    TEST_DATABASE_NAME
)

from datetime import date
from decimal import Decimal

from mysql.connector import IntegrityError

from Model.event_model import Event
from Model.inventory_model import Inventory
from Model.event_inventory_model import EventInventory


# ============================================================
# INTEGRATION TEST CONFIGURATION
# ============================================================

TEST_DATABASE_USER = "acm_test_user"


# ============================================================
# OPERATIONAL INTEGRATION TEST BASE
# ============================================================

@unittest.skipUnless(
    is_test_mode(),
    "Operational integration tests require ACM_TEST_MODE=1."
)
class OperationalIntegrationTestBase(unittest.TestCase):

    # ========================================================
    # TEST SETUP
    # ========================================================

    def setUp(self):

        self.connection = None
        self.cursor = None

        self.addCleanup(
            self.cleanup_database
        )

        self.validate_test_configuration()

        self.connection = get_connection()

        self.cursor = self.connection.cursor(
            buffered=True,
            dictionary=True
        )

        self.validate_test_connection()

        self.connection.rollback()

        self.connection.start_transaction()

        self.identifier = secrets.token_hex(8)

        self.cursor.execute("""
            INSERT INTO event_types (name, slug)
            VALUES (%s, %s)
        """, (self.identifier, self.identifier))

        self.type_id = self.cursor.lastrowid

    # ========================================================
    # DATABASE SAFETY VALIDATION
    # ========================================================

    def validate_test_configuration(self):

        self.assertTrue(
            is_test_mode()
        )

        config = get_database_config()

        self.assertEqual(
            config["database"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            TEST_DATABASE_NAME,
            "acm_test_database"
        )

        self.assertEqual(
            config["user"],
            TEST_DATABASE_USER
        )

    def validate_test_connection(self):

        self.cursor.execute("""
            SELECT
                DATABASE() AS database_name,
                CURRENT_USER() AS database_user
        """)

        record = self.cursor.fetchone()

        self.assertEqual(
            record["database_name"],
            TEST_DATABASE_NAME
        )

        self.assertEqual(
            record["database_user"],
            f"{TEST_DATABASE_USER}@localhost"
        )

        self.cursor.execute("""
            SHOW GRANTS
        """)

        grants = [
            next(iter(record.values()))
            for record in self.cursor.fetchall()
        ]

        self.assertEqual(
            len(grants),
            2,
            "Unexpected test database privileges."
        )

        normalized_grants = [
            grant.replace("\\_", "_").lower()
            for grant in grants
        ]

        self.assertTrue(
            any(
                grant.startswith(
                    "grant usage on *.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertTrue(
            any(
                grant.startswith(
                    "grant all privileges on "
                    "`acm_test_database`.* to "
                )
                for grant in normalized_grants
            )
        )

        self.assertFalse(
            any(
                "with grant option" in grant
                for grant in normalized_grants
            )
        )

    # ========================================================
    # TEST CLEANUP
    # ========================================================

    def cleanup_database(self):

        try:

            if self.connection is not None:

                if self.connection.is_connected():

                    self.connection.rollback()

        finally:

            try:

                if self.cursor is not None:

                    self.cursor.close()

            finally:

                if self.connection is not None:

                    self.connection.close()

    # ========================================================
    # FIXTURES
    # ========================================================

    def create_event(self):
        event = Event(
            type_id=self.type_id,
            location=self.identifier,
            event_date=date(2026, 12, 4),
            event_budget=Decimal("12.34")
        )
        event.save(connection=self.connection)
        return event

    def create_inventory(self, quantity=100):
        item = Inventory(
            item_code=secrets.token_hex(10),
            item_name=self.identifier,
            category='["Other"]',
            quantity=quantity,
            inventory_type="general",
            stock_type="reusable"
        )
        item.save(connection=self.connection)
        return item

    def allocate(self, event, item, quantity, distributed=0):
        allocation = EventInventory(
            event_id=event.id,
            inventory_id=item.id,
            quantity_allocated=quantity,
            quantity_distributed=distributed
        )
        allocation.save(connection=self.connection)
        return allocation

    def available(self, item):
        return next(
            row for row in EventInventory.get_available_inventory(
                connection=self.connection
            ) if row["id"] == item.id
        )


class TestOperationalIntegration(OperationalIntegrationTestBase):

    def test_event_creation_and_filters(self):
        event = self.create_event()
        record = Event.get_by_id(event.id, connection=self.connection)
        self.assertEqual(record["eventBudget"], Decimal("12.34"))
        self.assertEqual(record["typeSlug"], self.identifier)
        rows = Event.get_all(
            type_id=self.type_id,
            status="upcoming",
            search=self.identifier,
            connection=self.connection
        )
        self.assertEqual([row["id"] for row in rows], [event.id])

    def test_inventory_creation_and_filters(self):
        item = self.create_inventory()
        record = Inventory.get_by_id(item.id, connection=self.connection)
        self.assertEqual(record["quantity"], 100)
        self.assertEqual(record["donor_name"], "Anonymous")
        rows = Inventory.get_all(
            search=self.identifier,
            inventory_type="general",
            stock_type="reusable",
            connection=self.connection
        )
        self.assertEqual([row["id"] for row in rows], [item.id])

    def test_allocation_creation_and_read(self):
        event = self.create_event()
        item = self.create_inventory()
        allocation = self.allocate(event, item, 70, 20)
        record = EventInventory.get_by_id(
            allocation.id, connection=self.connection
        )
        self.assertEqual(record["quantityAllocated"], 70)
        self.assertEqual(record["quantityDistributed"], 20)
        self.assertEqual(record["inventoryId"], item.id)
        rows = EventInventory.get_by_event(event.id, connection=self.connection)
        self.assertEqual([row["id"] for row in rows], [allocation.id])
        self.assertEqual(self.available(item)["availableQuantity"], 30)

    def test_allocation_upsert(self):
        event = self.create_event()
        item = self.create_inventory()
        first = self.allocate(event, item, 70)
        second = self.allocate(event, item, 90, 10)
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.available(item)["totalAllocated"], 90)

    def test_multiple_event_allocation_limit(self):
        first = self.create_event()
        second = self.create_event()
        item = self.create_inventory()
        self.allocate(first, item, 70)
        with self.assertRaises(ValueError):
            self.allocate(second, item, 31)
        self.allocate(second, item, 30)
        self.assertEqual(self.available(item)["availableQuantity"], 0)

    def test_invalid_allocation_quantities(self):
        event = self.create_event()
        item = self.create_inventory()
        for quantity, distributed in ((-1, 0), (1, 2), (1, -1), (True, 0), (1.5, 0)):
            with self.subTest(quantity=quantity, distributed=distributed):
                with self.assertRaises(ValueError):
                    self.allocate(event, item, quantity, distributed)
        self.assertEqual(self.available(item)["totalAllocated"], 0)

    def test_allocation_id_mismatch(self):
        event = self.create_event()
        other = self.create_event()
        item = self.create_inventory()
        allocation = self.allocate(event, item, 20)
        allocation.event_id = other.id
        with self.assertRaises(ValueError):
            allocation.save(connection=self.connection)
        self.assertEqual(self.available(item)["totalAllocated"], 20)

    def test_stock_reduction_protection(self):
        item = self.create_inventory()
        self.allocate(self.create_event(), item, 70)
        item.quantity = 69
        with self.assertRaises(ValueError):
            item.update(connection=self.connection)
        self.assertEqual(Inventory.get_by_id(item.id, connection=self.connection)["quantity"], 100)
        item.quantity = 70
        item.update(connection=self.connection)
        self.assertEqual(self.available(item)["availableQuantity"], 0)
        item.quantity = 120
        item.update(connection=self.connection)
        self.assertEqual(self.available(item)["availableQuantity"], 50)

    def test_delete_allocated_inventory_rejected(self):
        item = self.create_inventory()
        allocation = self.allocate(self.create_event(), item, 0)
        with self.assertRaises(ValueError):
            Inventory.delete(item.id, connection=self.connection)
        self.assertIsNotNone(EventInventory.get_by_id(allocation.id, connection=self.connection))

    def test_delete_unallocated_inventory(self):
        item = self.create_inventory()
        self.assertTrue(Inventory.delete(item.id, connection=self.connection))
        self.assertFalse(Inventory.delete(item.id, connection=self.connection))
        self.assertIsNone(Inventory.get_by_id(item.id, connection=self.connection))

    def test_database_unique_constraint(self):
        event = self.create_event()
        item = self.create_inventory()
        self.allocate(event, item, 10)
        with self.assertRaises(IntegrityError) as error:
            self.cursor.execute("""
                INSERT INTO event_inventory (event_id, inventory_id)
                VALUES (%s, %s)
            """, (event.id, item.id))
        self.assertEqual(error.exception.errno, 1062)

    def test_database_distribution_constraint(self):
        event = self.create_event()
        item = self.create_inventory()
        # MySQL CHECK violations may be reported as DatabaseError,
        # rather than IntegrityError, depending on connector version.
        from mysql.connector import Error
        with self.assertRaises(Error) as error:
            self.cursor.execute("""
                INSERT INTO event_inventory (
                    event_id, inventory_id,
                    quantity_allocated, quantity_distributed
                ) VALUES (%s, %s, 1, 2)
            """, (event.id, item.id))
        self.assertEqual(error.exception.errno, 3819)

    def test_allocation_preserves_returned_and_consumed(self):
        event = self.create_event()
        item = self.create_inventory()
        allocation = self.allocate(event, item, 20, 10)
        self.cursor.execute("""
            UPDATE event_inventory
            SET quantity_returned = 2, quantity_consumed = 3
            WHERE id = %s
        """, (allocation.id,))
        self.allocate(event, item, 30, 15)
        self.cursor.execute("""
            SELECT quantity_returned, quantity_consumed
            FROM event_inventory WHERE id = %s
        """, (allocation.id,))
        self.assertEqual(self.cursor.fetchone(), {
            "quantity_returned": 2, "quantity_consumed": 3
        })

    def test_shared_transaction_rollback(self):
        self.cursor.execute("SAVEPOINT operational_fixture")
        event = self.create_event()
        item = self.create_inventory()
        allocation = self.allocate(event, item, 20)
        self.cursor.execute("ROLLBACK TO SAVEPOINT operational_fixture")
        self.assertIsNone(Event.get_by_id(event.id, connection=self.connection))
        self.assertIsNone(Inventory.get_by_id(item.id, connection=self.connection))
        self.assertIsNone(EventInventory.get_by_id(allocation.id, connection=self.connection))
        self.cursor.execute("RELEASE SAVEPOINT operational_fixture")


    def test_donation_exact_precision(self):
        from Model.donor_model import Donor

        donor = Donor(name=self.identifier, preferred_contact="email")
        donor.save(connection=self.connection)
        for amount, day in (("10.25", 4), ("20.75", 3), ("0.49", 2), ("100.99", 1)):
            Donor.add_donation(donor.id, date(2026, 12, day), "money",
                               Decimal(amount), connection=self.connection)
        record = Donor.get_by_id(donor.id, connection=self.connection)
        self.assertEqual(record.amount_donated, Decimal("132.48"))
        self.assertEqual(record.last_donation_date, date(2026, 12, 4))
        history = Donor.get_donations(donor.id, connection=self.connection)
        self.assertEqual(len(history), 4)
        self.assertEqual(sum(row["amount"] for row in history), Decimal("132.48"))

    def test_donation_shared_transaction_rollback(self):
        from Model.donor_model import Donor

        donor = Donor(name=self.identifier, preferred_contact="email", status="lapsed")
        donor.save(connection=self.connection)
        self.cursor.execute("SAVEPOINT donation_fixture")
        Donor.add_donation(donor.id, date(2026, 12, 4), "money",
                           Decimal("12.34"), connection=self.connection)
        self.assertEqual(Donor.get_by_id(donor.id, connection=self.connection).amount_donated,
                         Decimal("12.34"))
        self.cursor.execute("ROLLBACK TO SAVEPOINT donation_fixture")
        record = Donor.get_by_id(donor.id, connection=self.connection)
        self.assertEqual(record.amount_donated, Decimal("0.00"))
        self.assertIsNone(record.last_donation_date)
        self.assertEqual(record.status, "lapsed")
        self.assertEqual(Donor.get_donations(donor.id, connection=self.connection), [])
        self.cursor.execute("RELEASE SAVEPOINT donation_fixture")

    def test_donation_overflow_preserves_history(self):
        from Model.donor_model import Donor

        maximum = Decimal("9999999999999.99")
        donor = Donor(name=self.identifier, preferred_contact="email", amount_donated=maximum)
        donor.save(connection=self.connection)
        with self.assertRaises(ValueError):
            Donor.add_donation(donor.id, date(2026, 12, 4), "money",
                               Decimal("0.01"), connection=self.connection)
        self.assertEqual(Donor.get_by_id(donor.id, connection=self.connection).amount_donated,
                         maximum)
        self.assertEqual(Donor.get_donations(donor.id, connection=self.connection), [])


if __name__ == "__main__":
    unittest.main()
