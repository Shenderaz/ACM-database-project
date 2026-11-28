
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

    connection = mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", 3306)),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "acm_database"),
        charset="utf8mb4",
        autocommit=False,
        connection_timeout=10,
        time_zone="+00:00"
    )

    return connection


# ============================================================
# END OF DATABASE CONNECTION
# ============================================================
