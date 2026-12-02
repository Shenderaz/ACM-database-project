import os
import unittest
from unittest.mock import Mock, patch

from Logic.logic_utils import (
    LogicError,
    ValidationError,
    AuthenticationError,
    AuthorizationError,
    NotFoundError,
    ConflictError,
    logic_transaction,
)


# ============================================================
# EXCEPTION TESTS
# ============================================================

class TestLogicExceptions(unittest.TestCase):

    def test_base_exception(self):
        self.assertTrue(issubclass(LogicError, Exception))

    def test_validation_error(self):
        self.assertTrue(issubclass(ValidationError, LogicError))

    def test_authentication_error(self):
        self.assertTrue(issubclass(AuthenticationError, LogicError))

    def test_authorization_error(self):
        self.assertTrue(issubclass(AuthorizationError, LogicError))

    def test_not_found_error(self):
        self.assertTrue(issubclass(NotFoundError, LogicError))

    def test_conflict_error(self):
        self.assertTrue(issubclass(ConflictError, LogicError))


# ============================================================
# TRANSACTION UNIT TESTS
# ============================================================

class TestLogicTransaction(unittest.TestCase):

    def setUp(self):
        self.connection = Mock()
        patcher = patch(
            "Logic.logic_utils.get_connection",
            return_value=self.connection,
        )
        self.get_connection = patcher.start()
        self.addCleanup(patcher.stop)

    def test_connection_acquisition(self):
        with logic_transaction() as connection:
            self.assertIs(connection, self.connection)
            self.get_connection.assert_called_once_with()

    def test_transaction_started_before_yield(self):
        with logic_transaction():
            self.connection.start_transaction.assert_called_once_with()
            self.connection.commit.assert_not_called()

    def test_connection_acquisition_failure(self):
        error = RuntimeError("Connection unavailable")
        self.get_connection.side_effect = error
        with self.assertRaises(RuntimeError) as result:
            with logic_transaction():
                self.fail("Transaction should not yield")
        self.assertIs(result.exception, error)
        self.connection.close.assert_not_called()

    def test_successful_commit(self):
        with logic_transaction():
            pass
        self.connection.commit.assert_called_once_with()
        self.connection.rollback.assert_not_called()

    def test_successful_connection_cleanup(self):
        with logic_transaction():
            self.connection.close.assert_not_called()
        self.assertEqual(
            [call[0] for call in self.connection.mock_calls],
            ["start_transaction", "commit", "close"],
        )

    def test_body_failure_rolls_back_and_closes(self):
        error = ValidationError("Invalid input")
        with self.assertRaises(ValidationError) as result:
            with logic_transaction():
                raise error
        self.assertIs(result.exception, error)
        self.connection.commit.assert_not_called()
        self.assertEqual(
            [call[0] for call in self.connection.mock_calls],
            ["start_transaction", "rollback", "close"],
        )

    def test_start_failure(self):
        error = RuntimeError("Cannot start transaction")
        self.connection.start_transaction.side_effect = error
        with self.assertRaises(RuntimeError) as result:
            with logic_transaction():
                self.fail("Transaction should not yield")
        self.assertIs(result.exception, error)
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

    def test_commit_failure(self):
        error = RuntimeError("Commit failed")
        self.connection.commit.side_effect = error
        with self.assertRaises(RuntimeError) as result:
            with logic_transaction():
                pass
        self.assertIs(result.exception, error)
        self.assertEqual(
            [call[0] for call in self.connection.mock_calls],
            ["start_transaction", "commit", "rollback", "close"],
        )

    def test_base_exception_rolls_back(self):
        with self.assertRaises(KeyboardInterrupt):
            with logic_transaction():
                raise KeyboardInterrupt()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()
        self.connection.commit.assert_not_called()


# ============================================================
# DATABASE INTEGRATION TESTS
# ============================================================

@unittest.skipUnless(
    os.getenv("ACM_TEST_MODE") == "1",
    "Integration tests require ACM_TEST_MODE=1",
)
class TestLogicTransactionIntegration(unittest.TestCase):

    def setUp(self):
        from Database.database import get_connection

        self.connection = get_connection()
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor(buffered=True)
        self.addCleanup(self.cursor.close)

        self.cursor.execute("SELECT DATABASE(), CURRENT_USER()")
        database, user = self.cursor.fetchone()
        self.assertEqual(database, "acm_test_database")
        self.assertEqual(user, "acm_test_user@localhost")

        self.cursor.execute(
            "CREATE TEMPORARY TABLE logic_utils_test_fixture "
            "(id INT PRIMARY KEY) ENGINE=InnoDB"
        )
        self.connection.commit()

        # Keep the real session open for inspecting the temporary table.
        # Connection closure itself is verified by the unit tests.
        self.wrapper = Mock(wraps=self.connection)
        self.wrapper.close = Mock()
        patcher = patch(
            "Logic.logic_utils.get_connection",
            return_value=self.wrapper,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_actual_commit(self):
        with logic_transaction():
            self.assertTrue(self.connection.in_transaction)
            self.cursor.execute(
                "INSERT INTO logic_utils_test_fixture (id) VALUES (%s)",
                (1,),
            )
        self.assertFalse(self.connection.in_transaction)
        self.cursor.execute("SELECT id FROM logic_utils_test_fixture")
        self.assertEqual(self.cursor.fetchall(), [(1,)])
        self.wrapper.close.assert_called_once_with()

    def test_actual_rollback(self):
        with self.assertRaises(ValidationError):
            with logic_transaction():
                self.assertTrue(self.connection.in_transaction)
                self.cursor.execute(
                    "INSERT INTO logic_utils_test_fixture (id) VALUES (%s)",
                    (1,),
                )
                raise ValidationError("Intentional rollback")
        self.assertFalse(self.connection.in_transaction)
        self.cursor.execute("SELECT id FROM logic_utils_test_fixture")
        self.assertEqual(self.cursor.fetchall(), [])
        self.wrapper.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
