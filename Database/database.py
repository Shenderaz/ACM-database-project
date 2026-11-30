
import os
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv


# ============================================================
# DATABASE CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

load_dotenv(PROJECT_DIR / ".env")

LIVE_DATABASE_NAME = "acm_database"

TEST_DATABASE_NAME = "acm_test_database"

# ============================================================
# DATABASE ENVIRONMENT SELECTION
# ============================================================

def is_test_mode():

    mode = os.getenv("ACM_TEST_MODE", "0")

    if mode not in ("0", "1"):

        raise RuntimeError(
            "ACM_TEST_MODE must be 0 or 1."
        )

    return mode == "1"


def get_database_config():

    if is_test_mode():

        database_name = os.getenv("TEST_DB_NAME")

        if database_name != TEST_DATABASE_NAME:

            raise RuntimeError(
                "Testing requires acm_test_database."
            )

        username = os.getenv("TEST_DB_USER")
        password = os.getenv("TEST_DB_PASSWORD")

        if not username or not password:

            raise RuntimeError(
                "Separate test database credentials "
                "are required."
            )

        if username == os.getenv("DB_USER"):

            raise RuntimeError(
                "The test database must use a "
                "separate database user."
            )

        return {
            "host": os.getenv(
                "TEST_DB_HOST", "localhost"
            ),
            "port": int(
                os.getenv("TEST_DB_PORT", 3306)
            ),
            "user": username,
            "password": password,
            "database": database_name
        }

    database_name = os.getenv(
        "DB_NAME",
        LIVE_DATABASE_NAME
    )

    if database_name == TEST_DATABASE_NAME:

        raise RuntimeError(
            "The test database requires ACM_TEST_MODE=1."
        )

    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", 3306)),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "database": database_name
    }

# ============================================================
# DATABASE CONNECTION
# ============================================================

def get_connection():
    """
    Establish and return a MySQL database connection.

    Supports existing ACM Dashboard functionality and
    the account management system.

    The calling function is responsible for:
        - Committing successful transactions
        - Rolling back failed transactions
        - Closing cursors
        - Closing the database connection
    """

    config = get_database_config()

    connection = mysql.connector.connect(
        **config,
        charset="utf8mb4",
        autocommit=False,
        connection_timeout=10,
        time_zone="+00:00"
    )

    if is_test_mode():

        if connection.database != TEST_DATABASE_NAME:

            connection.close()

            raise RuntimeError(
                "Unsafe database connection detected. "
                "Integration testing has been stopped."
            )

    return connection


# ============================================================
# END OF DATABASE CONNECTION
# ============================================================
