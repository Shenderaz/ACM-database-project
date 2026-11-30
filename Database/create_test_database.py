import os
import secrets
from getpass import getpass

import mysql.connector
from mysql.connector import errorcode

from Database.database import (
    get_database_config,
    is_test_mode,
    LIVE_DATABASE_NAME,
    TEST_DATABASE_NAME
)


# ============================================================
# TEST DATABASE CONFIGURATION
# ============================================================

TEST_DATABASE_USER = "acm_test_user"
TEST_DATABASE_HOST = "localhost"

DATABASE_CHARACTER_SET = "utf8mb4"
DATABASE_COLLATION = "utf8mb4_0900_ai_ci"


# ============================================================
# ENVIRONMENT VALIDATION
# ============================================================

def validate_provisioning_environment():

    if is_test_mode():

        raise RuntimeError(
            "Disable ACM_TEST_MODE before provisioning "
            "the test database."
        )

    config = get_database_config()

    if config["database"] != LIVE_DATABASE_NAME:

        raise RuntimeError(
            "Unexpected live database configuration."
        )

    if TEST_DATABASE_NAME != "acm_test_database":

        raise RuntimeError(
            "Unexpected test database name."
        )

    if TEST_DATABASE_NAME.lower() == LIVE_DATABASE_NAME.lower():

        raise RuntimeError(
            "The test database must differ from "
            "the live database."
        )

    if config["user"] == TEST_DATABASE_USER:

        raise RuntimeError(
            "The test user must differ from "
            "the live database user."
        )

    if os.getenv(
        "TEST_DB_NAME",
        TEST_DATABASE_NAME
    ) != TEST_DATABASE_NAME:

        raise RuntimeError(
            "Invalid TEST_DB_NAME configuration."
        )

    if os.getenv(
        "TEST_DB_USER",
        TEST_DATABASE_USER
    ) != TEST_DATABASE_USER:

        raise RuntimeError(
            "Invalid TEST_DB_USER configuration."
        )

    return config


# ============================================================
# EXISTING DATABASE AND USER VALIDATION
# ============================================================

def validate_test_resources(cursor):

    cursor.execute("""
        SELECT SCHEMA_NAME
        FROM information_schema.SCHEMATA
        WHERE LOWER(SCHEMA_NAME) = LOWER(%s)
    """, (
        TEST_DATABASE_NAME,
    ))

    if cursor.fetchone() is not None:

        raise RuntimeError(
            "The test database already exists. "
            "Existing databases will not be overwritten."
        )

    cursor.execute("""
        SELECT User, Host
        FROM mysql.user
        WHERE User = %s
    """, (
        TEST_DATABASE_USER,
    ))

    if cursor.fetchall():

        raise RuntimeError(
            "The test database user already exists. "
            "Existing users will not be modified."
        )


# ============================================================
# CREATE TEST DATABASE
# ============================================================

def create_test_database(cursor):

    cursor.execute(
        f"CREATE DATABASE `{TEST_DATABASE_NAME}` "
        f"CHARACTER SET {DATABASE_CHARACTER_SET} "
        f"COLLATE {DATABASE_COLLATION}"
    )

    print(
        f"Created test database: "
        f"{TEST_DATABASE_NAME}"
    )


# ============================================================
# CREATE RESTRICTED TEST USER
# ============================================================

def create_test_user(cursor, password):

    cursor.execute("""
        CREATE USER %s@%s
        IDENTIFIED BY %s
    """, (
        TEST_DATABASE_USER,
        TEST_DATABASE_HOST,
        password
    ))

    print(
        f"Created restricted database user: "
        f"{TEST_DATABASE_USER}"
    )


# ============================================================
# GRANT TEST DATABASE PRIVILEGES
# ============================================================

def grant_test_privileges(cursor):

    # MySQL database-level grants may interpret underscores
    # as wildcard characters unless partial_revokes is enabled.

    cursor.execute(
        "SELECT @@GLOBAL.partial_revokes"
    )

    partial_revokes = bool(
        cursor.fetchone()[0]
    )

    grant_database = TEST_DATABASE_NAME

    if not partial_revokes:

        grant_database = grant_database.replace(
            "_",
            r"\_"
        )

    cursor.execute(
        f"""
        GRANT ALL PRIVILEGES
        ON `{grant_database}`.*
        TO %s@%s
        """,
        (
            TEST_DATABASE_USER,
            TEST_DATABASE_HOST
        )
    )

    print(
        "Granted privileges exclusively "
        "on the test database."
    )


# ============================================================
# VERIFY TEST DATABASE ISOLATION
# ============================================================

def verify_test_database(
    host,
    port,
    password
):

    connection = None
    cursor = None

    try:

        connection = mysql.connector.connect(
            host=host,
            port=port,
            user=TEST_DATABASE_USER,
            password=password,
            database=TEST_DATABASE_NAME,
            charset=DATABASE_CHARACTER_SET,
            autocommit=False,
            connection_timeout=10,
            time_zone="+00:00"
        )

        cursor = connection.cursor(
            buffered=True
        )

        # ----------------------------------------
        # Verify selected database and identity
        # ----------------------------------------

        cursor.execute("""
            SELECT DATABASE(), CURRENT_USER()
        """)

        selected_database, current_user = (
            cursor.fetchone()
        )

        if selected_database != TEST_DATABASE_NAME:

            raise RuntimeError(
                "Test database selection failed."
            )

        expected_user = (
            f"{TEST_DATABASE_USER}@"
            f"{TEST_DATABASE_HOST}"
        )

        if current_user != expected_user:

            raise RuntimeError(
                "Unexpected MySQL account identity."
            )

        print(
            "Test database connection verified."
        )

        # ----------------------------------------
        # Verify assigned privileges
        # ----------------------------------------

        cursor.execute("SHOW GRANTS")

        grants = [
            row[0]
            for row in cursor.fetchall()
        ]

        print("\nTest user privileges:")

        for grant in grants:

            print(f"  {grant}")

        normalized_grants = [
            grant.replace(r"\_", "_").upper()
            for grant in grants
        ]

        if len(normalized_grants) != 2:

            raise RuntimeError(
                "Unexpected number of privilege grants."
            )

        if not any(
            grant.startswith(
                "GRANT USAGE ON *.* TO "
            )
            for grant in normalized_grants
        ):

            raise RuntimeError(
                "Unexpected global privilege configuration."
            )

        expected_grant = (
            "GRANT ALL PRIVILEGES ON "
            f"`{TEST_DATABASE_NAME.upper()}`.* TO "
        )

        if not any(
            grant.startswith(expected_grant)
            for grant in normalized_grants
        ):

            raise RuntimeError(
                "Expected test database privileges "
                "were not found."
            )

        if any(
            "WITH GRANT OPTION" in grant
            for grant in normalized_grants
        ):

            raise RuntimeError(
                "The test user must not be permitted "
                "to grant privileges."
            )

        cursor.execute("SELECT CURRENT_ROLE()")

        if cursor.fetchone()[0] != "NONE":

            raise RuntimeError(
                "Unexpected active MySQL roles."
            )

        print(
            "Restricted privileges verified."
        )

        # ----------------------------------------
        # Verify live database access is denied
        # ----------------------------------------

        try:

            cursor.execute(
                f"USE `{LIVE_DATABASE_NAME}`"
            )

        except mysql.connector.Error as error:

            if error.errno != (
                errorcode.ER_DBACCESS_DENIED_ERROR
            ):

                raise

            print(
                "Live database selection correctly denied."
            )

        else:

            raise RuntimeError(
                "SECURITY FAILURE: Test user can "
                "select the live database."
            )

        # ----------------------------------------
        # Verify qualified live table access
        # ----------------------------------------

        try:

            cursor.execute(
                f"SELECT 1 "
                f"FROM `{LIVE_DATABASE_NAME}`.`users` "
                f"LIMIT 0"
            )

            cursor.fetchall()

        except mysql.connector.Error as error:

            if error.errno not in (
                errorcode.ER_DBACCESS_DENIED_ERROR,
                errorcode.ER_TABLEACCESS_DENIED_ERROR
            ):

                raise

            print(
                "Live table access correctly denied."
            )

        else:

            raise RuntimeError(
                "SECURITY FAILURE: Test user can "
                "access live database tables."
            )

        # ----------------------------------------
        # Verify test database remains selected
        # ----------------------------------------

        cursor.execute("SELECT DATABASE()")

        if cursor.fetchone()[0] != TEST_DATABASE_NAME:

            raise RuntimeError(
                "Unexpected database selection."
            )

        print(
            "\nTest database isolation verified."
        )

    finally:

        if cursor is not None:
            cursor.close()

        if connection is not None:
            connection.close()


# ============================================================
# TEST DATABASE PROVISIONING
# ============================================================

def provision_test_database():

    connection = None
    cursor = None

    database_created = False
    user_created = False

    config = validate_provisioning_environment()

    host = os.getenv(
        "TEST_DB_HOST",
        "localhost"
    )

    port = int(
        os.getenv("TEST_DB_PORT", "3306")
    )

    if host != "localhost":

        raise RuntimeError(
            "Test database provisioning is restricted "
            "to localhost."
        )

    if (
        config["host"] not in (
            "localhost",
            "127.0.0.1",
            "::1"
        )
        or int(config["port"]) != port
    ):

        raise RuntimeError(
            "This provisioning script requires the live "
            "and test databases to use the same local "
            "MySQL server."
        )

    print("=" * 60)
    print("ACM DASHBOARD - TEST DATABASE PROVISIONING")
    print("=" * 60)

    print(f"\nMySQL host: {host}")
    print(f"MySQL port: {port}")
    print(f"Live database: {LIVE_DATABASE_NAME}")
    print(f"Test database: {TEST_DATABASE_NAME}")
    print(f"Test user: {TEST_DATABASE_USER}")

    print(
        "\nExisting live application records "
        "will not be modified."
    )

    confirmation = input(
        "\nType CREATE TEST DATABASE to continue: "
    ).strip()

    if confirmation != "CREATE TEST DATABASE":

        print("Provisioning cancelled.")

        return False

    administrator = input(
        "\nMySQL administrator username [root]: "
    ).strip() or "root"

    administrator_password = getpass(
        "MySQL administrator password: "
    )

    test_password = secrets.token_urlsafe(32)

    try:

        connection = mysql.connector.connect(
            host=host,
            port=port,
            user=administrator,
            password=administrator_password,
            charset=DATABASE_CHARACTER_SET,
            autocommit=True,
            connection_timeout=10
        )

        cursor = connection.cursor(
            buffered=True
        )

        # ----------------------------------------
        # Confirm live database exists
        # ----------------------------------------

        cursor.execute("""
            SELECT
                DEFAULT_CHARACTER_SET_NAME,
                DEFAULT_COLLATION_NAME
            FROM information_schema.SCHEMATA
            WHERE SCHEMA_NAME = %s
        """, (
            LIVE_DATABASE_NAME,
        ))

        live_schema = cursor.fetchone()

        if live_schema != (
            DATABASE_CHARACTER_SET,
            DATABASE_COLLATION
        ):

            raise RuntimeError(
                "Live database character set or "
                "collation does not match expectations."
            )

        # ----------------------------------------
        # Validate existing resources
        # ----------------------------------------

        validate_test_resources(cursor)

        # ----------------------------------------
        # Create test database and user
        # ----------------------------------------

        create_test_database(cursor)

        database_created = True

        create_test_user(
            cursor,
            test_password
        )

        user_created = True

        grant_test_privileges(cursor)

        # ----------------------------------------
        # Verify database isolation
        # ----------------------------------------

        verify_test_database(
            host,
            port,
            test_password
        )

        # ----------------------------------------
        # Display environment configuration
        # ----------------------------------------

        print("\n" + "=" * 60)
        print("TEST DATABASE CREATED SUCCESSFULLY")
        print("=" * 60)

        print(
            "\nUpdate the following values "
            "in your local .env file:"
        )

        print("\nACM_TEST_MODE=0")
        print(f"TEST_DB_HOST={host}")
        print(f"TEST_DB_PORT={port}")
        print(f"TEST_DB_NAME={TEST_DATABASE_NAME}")
        print(f"TEST_DB_USER={TEST_DATABASE_USER}")
        print(f"TEST_DB_PASSWORD={test_password}")

        print(
            "\nKeep these credentials private."
        )

        print(
            "Do not commit your .env file to Git."
        )

        print(
            "The test database has not been initialized."
        )

        return True

    except Exception:

        print(
            "\nTest database provisioning failed."
        )

        if user_created:

            print(
                "A new test user was created. "
                "Manual review is required."
            )

        if database_created:

            print(
                "A new test database was created. "
                "Manual review is required."
            )

        print(
            "No automatic database or user deletion "
            "will be attempted."
        )

        raise

    finally:

        if cursor is not None:
            cursor.close()

        if connection is not None:
            connection.close()


# ============================================================
# SCRIPT ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:

        provision_test_database()

    except Exception as error:

        print(f"\nError: {error}")

        raise SystemExit(1)