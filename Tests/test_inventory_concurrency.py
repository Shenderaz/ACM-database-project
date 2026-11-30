import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Event as ThreadEvent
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
    "Concurrency integration tests require ACM_TEST_MODE=1."
)
class ConcurrencyIntegrationTestBase(unittest.TestCase):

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


class TestInventoryConcurrency(ConcurrencyIntegrationTestBase):

    def setUp(self):
        super().setUp()
        self.first = self.create_event()
        self.second = self.create_event()
        self.item = self.create_inventory()
        self.addCleanup(self.remove_fixtures)
        self.connection.commit()
        self.connection.start_transaction()

    def remove_fixtures(self):
        self.connection.rollback()
        self.validate_test_connection()
        self.connection.rollback()
        self.connection.start_transaction()
        try:
            self.cursor.execute("""
                DELETE FROM event_inventory
                WHERE inventory_id = %s
            """, (self.item.id,))
            self.cursor.execute("""
                DELETE FROM inventory
                WHERE id = %s AND item_name = %s
            """, (self.item.id, self.identifier))
            self.cursor.execute("""
                DELETE FROM events
                WHERE id IN (%s, %s) AND type_id = %s
            """, (self.first.id, self.second.id, self.type_id))
            self.cursor.execute("""
                DELETE FROM event_types
                WHERE id = %s AND slug = %s
            """, (self.type_id, self.identifier))
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def compete(self, operation, rollback=False):
        ready = ThreadEvent()

        def worker():
            connection = get_connection()
            try:
                # Reuse the safety validator without sharing a cursor.
                validator = ConcurrencyIntegrationTestBase()
                validator.cursor = connection.cursor(
                    buffered=True,
                    dictionary=True
                )
                try:
                    validator.validate_test_configuration()
                    validator.validate_test_connection()
                    validator.cursor.execute(
                        "SET SESSION innodb_lock_wait_timeout = 5"
                    )
                finally:
                    validator.cursor.close()
                connection.rollback()
                connection.start_transaction()
                ready.set()
                try:
                    operation(connection)
                    connection.commit()
                    return None
                except ValueError as error:
                    connection.rollback()
                    return str(error)
            finally:
                connection.rollback()
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(worker)
            try:
                self.assertTrue(ready.wait(10))
                # The first transaction still holds the inventory lock.
                # A completed operation here would violate serialization.
                from concurrent.futures import TimeoutError
                with self.assertRaises(TimeoutError):
                    future.result(timeout=0.25)
            finally:
                if rollback:
                    self.connection.rollback()
                else:
                    self.connection.commit()
            result = future.result(timeout=15)
        self.connection.start_transaction()
        return result

    def competing_allocation(self, connection):
        EventInventory(
            event_id=self.second.id,
            inventory_id=self.item.id,
            quantity_allocated=60
        ).save(connection=connection)

    def test_competing_allocations(self):
        self.allocate(self.first, self.item, 70)
        result = self.compete(self.competing_allocation)
        self.assertIn("exceeds available inventory", result)
        self.assertEqual(self.available(self.item)["availableQuantity"], 30)

    def test_competing_stock_reduction(self):
        self.allocate(self.first, self.item, 70)
        self.item.quantity = 50
        result = self.compete(
            lambda connection: self.item.update(connection=connection)
        )
        self.assertIsNotNone(result)
        record = Inventory.get_by_id(
            self.item.id, connection=self.connection
        )
        self.assertEqual(record["quantity"], 100)
        self.assertEqual(self.available(self.item)["availableQuantity"], 30)

    def test_competing_deletion(self):
        self.allocate(self.first, self.item, 70)
        result = self.compete(
            lambda connection: Inventory.delete(
                self.item.id, connection=connection
            )
        )
        self.assertIn("allocation records", result)
        self.assertEqual(self.available(self.item)["availableQuantity"], 30)

    def test_rollback_releases_stock(self):
        self.allocate(self.first, self.item, 70)
        result = self.compete(self.competing_allocation, rollback=True)
        self.assertIsNone(result)
        self.assertEqual(self.available(self.item)["availableQuantity"], 40)


if __name__ == "__main__":
    unittest.main()
