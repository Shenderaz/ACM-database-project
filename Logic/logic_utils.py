from contextlib import contextmanager

from Database.database import get_connection


# ============================================================
# LOGIC EXCEPTIONS
# ============================================================

class LogicError(Exception):
    """
    Base exception for expected business logic failures.
    """


class ValidationError(LogicError):
    """
    Raised when submitted information is invalid.
    """


class AuthenticationError(LogicError):
    """
    Raised when authentication is unsuccessful.
    """


class AccountAccessDenied(AuthenticationError):
    """A verified login or recently invalidated session is restricted."""

    def __init__(self, account_status):

        if account_status not in ("Suspended", "Disabled"):

            raise ValueError("Invalid restricted account status.")

        self.account_status = account_status
        super().__init__("Account access is restricted.")


class AuthorizationError(LogicError):
    """
    Raised when an operation is not permitted.
    """


class NotFoundError(LogicError):
    """
    Raised when a requested record does not exist.
    """


class ConflictError(LogicError):
    """
    Raised when an operation conflicts with existing data
    or the current state of a record.
    """


# ============================================================
# DATABASE TRANSACTION SUPPORT
# ============================================================

@contextmanager
def logic_transaction():
    """
    Provide a shared transaction for coordinated model
    operations.

    Commit all changes when the operation succeeds.

    Roll back all changes when the operation fails.

    The calling Logic function is responsible for passing
    the shared connection to participating model methods.
    """

    connection = get_connection()

    try:

        connection.start_transaction()

        yield connection

        connection.commit()

    except BaseException:

        connection.rollback()

        raise

    finally:

        connection.close()
