
import json
import re
import sys
import warnings

from getpass import getpass, GetPassWarning

from werkzeug.security import generate_password_hash

from Database.database import get_connection

from Database.run_sql_file import (
    ACCOUNT_SEED_MIGRATION,
    migration_exists,
    initial_admin_created,
    administrator_exists,
    record_initial_admin_creation,
    acquire_migration_lock,
    release_migration_lock
)


# ============================================================
# INITIAL ADMINISTRATOR CONFIGURATION
# ============================================================

DATABASE_NAME = "acm_database"

DATABASE_SETUP_LOCK = "acm_database.database_setup"

ADMIN_CREATION_LOCK = "acm_database.initial_admin"

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128


# ============================================================
# CUSTOM EXCEPTIONS
# ============================================================

class AdministratorCreationError(Exception):
    """
    Raised when initial administrator creation
    cannot safely proceed.
    """

    pass


# ============================================================
# INPUT VALIDATION
# ============================================================

def validate_username(username):

    if not 3 <= len(username) <= 100:

        raise ValueError(
            "Username must contain between "
            "3 and 100 characters."
        )

    if not re.fullmatch(
        r"[A-Za-z0-9_.-]+",
        username
    ):

        raise ValueError(
            "Username may contain letters, numbers, "
            "underscores, periods and hyphens only."
        )


def validate_email(email):

    if len(email) > 255:

        raise ValueError(
            "Email address is too long."
        )

    if not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        email
    ):

        raise ValueError(
            "Enter a valid email address."
        )


def validate_name(name, field_name):

    if not name:

        raise ValueError(
            f"{field_name} is required."
        )

    if len(name) > 100:

        raise ValueError(
            f"{field_name} cannot exceed "
            f"100 characters."
        )


def validate_password(
    password,
    username,
    email
):

    if len(password) < MIN_PASSWORD_LENGTH:

        raise ValueError(
            f"Password must contain at least "
            f"{MIN_PASSWORD_LENGTH} characters."
        )

    if len(password) > MAX_PASSWORD_LENGTH:

        raise ValueError(
            f"Password cannot exceed "
            f"{MAX_PASSWORD_LENGTH} characters."
        )

    if not password.strip():

        raise ValueError(
            "Password cannot contain only whitespace."
        )

    if password.casefold() in {
        username.casefold(),
        email.casefold()
    }:

        raise ValueError(
            "Password cannot match your username "
            "or email address."
        )


# ============================================================
# SECURE TERMINAL INPUT
# ============================================================

def prompt_for_value(prompt, validator):

    while True:

        value = input(prompt).strip()

        try:

            validator(value)

            return value

        except ValueError as error:

            print(f"Invalid input: {error}")
            print()


def prompt_for_password(username, email):

    while True:

        # Refuse password input if the terminal cannot
        # securely hide the entered characters.

        with warnings.catch_warnings():

            warnings.simplefilter(
                "error",
                GetPassWarning
            )

            password = getpass(
                "Password: "
            )

            confirm_password = getpass(
                "Confirm password: "
            )

        try:

            validate_password(
                password,
                username,
                email
            )

            if password != confirm_password:

                raise ValueError(
                    "Passwords do not match."
                )

            return password

        except ValueError as error:

            print(f"Invalid password: {error}")
            print()


# ============================================================
# ADMINISTRATOR INFORMATION COLLECTION
# ============================================================

def collect_administrator_information():

    print()
    print("INITIAL ADMINISTRATOR INFORMATION")
    print("-" * 60)
    print()

    first_name = prompt_for_value(
        "First name: ",
        lambda value: validate_name(
            value,
            "First name"
        )
    )

    last_name = prompt_for_value(
        "Last name: ",
        lambda value: validate_name(
            value,
            "Last name"
        )
    )

    username = prompt_for_value(
        "Username: ",
        validate_username
    )

    email = prompt_for_value(
        "Email address: ",
        validate_email
    ).lower()

    print()
    print("PASSWORD REQUIREMENTS")
    print("-" * 60)

    print(
        f"Minimum length: "
        f"{MIN_PASSWORD_LENGTH} characters"
    )

    print(
        f"Maximum length: "
        f"{MAX_PASSWORD_LENGTH} characters"
    )

    print(
        "Use a unique password or strong passphrase."
    )

    print(
        "Password input will remain hidden."
    )

    print()

    password = prompt_for_password(
        username,
        email
    )

    # Hash the password immediately.
    # Never store the plaintext password in MySQL.

    password_hash = generate_password_hash(
        password,
        method="scrypt"
    )

    del password

    return {
        "first_name": first_name,
        "last_name": last_name,
        "username": username,
        "email": email,
        "password_hash": password_hash
    }


# ============================================================
# ADMINISTRATOR CREATION CONFIRMATION
# ============================================================

def confirm_administrator_creation(admin_data):

    print()
    print("=" * 60)
    print("CONFIRM INITIAL ADMINISTRATOR")
    print("=" * 60)

    print(
        f"Name: "
        f"{admin_data['first_name']} "
        f"{admin_data['last_name']}"
    )

    print(
        f"Username: {admin_data['username']}"
    )

    print(
        f"Email: {admin_data['email']}"
    )

    print("Authorization role: Admin")
    print("Account status: Active")
    print("Email verification: Unverified")

    print()
    print(
        "This operation can only be completed "
        "once per database installation."
    )

    print(
        "After successful creation, this initialization "
        "script will no longer create another administrator."
    )

    print()

    confirmation = input(
        "Type CREATE ADMIN to continue: "
    ).strip()

    return confirmation == "CREATE ADMIN"


# ============================================================
# DATABASE TARGET VALIDATION
# ============================================================

def validate_database_target(cursor):

    cursor.execute("SELECT DATABASE()")

    selected_database = cursor.fetchone()[0]

    if selected_database != DATABASE_NAME:

        raise AdministratorCreationError(
            f"Incorrect database selected. "
            f"Expected '{DATABASE_NAME}', "
            f"received '{selected_database}'."
        )


# ============================================================
# TRANSACTIONAL STORAGE VALIDATION
# ============================================================

def validate_administrator_storage_engines(cursor):

    required_tables = {
        "users",
        "user_profiles",
        "user_preferences",
        "roles",
        "user_roles",
        "permissions",
        "role_permissions",
        "audit_logs",
        "schema_migrations"
    }

    cursor.execute("""
        SELECT table_name, engine
        FROM information_schema.tables
        WHERE table_schema = %s
    """, (
        DATABASE_NAME,
    ))

    existing_tables = {
        table_name: engine
        for table_name, engine in cursor.fetchall()
    }

    for table_name in required_tables:

        engine = existing_tables.get(
            table_name
        )

        if (
            engine is None
            or engine.upper() != "INNODB"
        ):

            raise AdministratorCreationError(
                f"Required table '{table_name}' "
                f"must exist and use InnoDB."
            )


# ============================================================
# INITIAL ADMINISTRATOR ELIGIBILITY CHECK
# ============================================================

def validate_initial_admin_creation(cursor):

    # ----------------------------------------
    # Verify account seed migration
    # ----------------------------------------

    if not migration_exists(
        cursor,
        ACCOUNT_SEED_MIGRATION
    ):

        raise AdministratorCreationError(
            "Account seed initialization has not "
            "been completed. Run database setup first."
        )

    # ----------------------------------------
    # Check permanent initialization record
    # ----------------------------------------

    if initial_admin_created(cursor):

        raise AdministratorCreationError(
            "Initial administrator creation has "
            "already been completed. "
            "This operation cannot be repeated."
        )

    # ----------------------------------------
    # Check existing administrator accounts
    # ----------------------------------------

    if administrator_exists(cursor):

        raise AdministratorCreationError(
            "An administrator account already exists. "
            "Initial administrator creation is prohibited."
        )


# ============================================================
# ADMIN ROLE VALIDATION
# ============================================================

def get_admin_role_id(cursor):

    cursor.execute("""
        SELECT id
        FROM roles
        WHERE name = %s
    """, (
        "Admin",
    ))

    role = cursor.fetchone()

    if role is None:

        raise AdministratorCreationError(
            "The Admin authorization role was not found. "
            "Verify account seed initialization."
        )

    return role[0]


def validate_admin_permissions(cursor, role_id):

    cursor.execute("""
        SELECT p.name
        FROM role_permissions rp
        JOIN permissions p
          ON p.id = rp.permission_id
        WHERE rp.role_id = %s
    """, (
        role_id,
    ))

    assigned_permissions = {
        row[0] for row in cursor.fetchall()
    }

    required_permissions = {
        "users.manage",
        "users.approve",
        "users.reject",
        "users.suspend",
        "users.restore",
        "users.restrict",
        "users.assign_roles",
        "users.manage_permissions",
        "users.reset_password",
        "users.disable",
        "users.delete",
        "contributors.manage_roles",
        "contributors.assign_roles",
        "contributors.manage_permissions",
        "audit.view"
    }

    missing_permissions = (
        required_permissions - assigned_permissions
    )

    if missing_permissions:

        raise AdministratorCreationError(
            "The Admin role is missing required permissions: "
            + ", ".join(sorted(missing_permissions))
        )


# ============================================================
# ACCOUNT DUPLICATION CHECK
# ============================================================

def validate_unique_account(
    cursor,
    username,
    email
):

    cursor.execute("""
        SELECT id
        FROM users
        WHERE username = %s
           OR email = %s
        LIMIT 1
    """, (
        username,
        email
    ))

    existing_account = cursor.fetchone()

    if existing_account is not None:

        raise AdministratorCreationError(
            "An account with the supplied username "
            "or email address already exists."
        )


# ============================================================
# CREATE ADMINISTRATOR USER ACCOUNT
# ============================================================

def create_user_account(cursor, admin_data):

    cursor.execute("""
        INSERT INTO users (
            username,
            email,
            password_hash,
            account_status,
            session_version,
            approved_at
        )
        VALUES (
            %s,
            %s,
            %s,
            'Active',
            1,
            UTC_TIMESTAMP()
        )
    """, (
        admin_data["username"],
        admin_data["email"],
        admin_data["password_hash"]
    ))

    user_id = cursor.lastrowid

    if not user_id:

        raise AdministratorCreationError(
            "Unable to retrieve the newly created user ID."
        )

    print("Administrator user account created")

    return user_id


# ============================================================
# CREATE ADMINISTRATOR PROFILE
# ============================================================

def create_user_profile(
    cursor,
    user_id,
    admin_data
):

    cursor.execute("""
        INSERT INTO user_profiles (
            user_id,
            first_name,
            last_name,
            volunteer_interest
        )
        VALUES (
            %s,
            %s,
            %s,
            FALSE
        )
    """, (
        user_id,
        admin_data["first_name"],
        admin_data["last_name"]
    ))

    print("Administrator profile created")


# ============================================================
# CREATE ADMINISTRATOR PREFERENCES
# ============================================================

def create_user_preferences(cursor, user_id):

    cursor.execute("""
        INSERT INTO user_preferences (
            user_id,
            preferred_contact,
            email_notifications,
            event_notifications,
            in_app_notifications,
            theme,
            default_page,
            admin_view_enabled
        )
        VALUES (
            %s,
            'Email',
            FALSE,
            FALSE,
            TRUE,
            'Default',
            'events',
            TRUE
        )
    """, (
        user_id,
    ))

    print("Administrator preferences created")


# ============================================================
# ASSIGN ADMIN AUTHORIZATION ROLE
# ============================================================

def assign_admin_role(
    cursor,
    user_id,
    role_id
):

    cursor.execute("""
        INSERT INTO user_roles (
            user_id,
            role_id,
            assigned_by
        )
        VALUES (
            %s,
            %s,
            NULL
        )
    """, (
        user_id,
        role_id
    ))

    print("Admin authorization role assigned")


# ============================================================
# INITIAL ADMINISTRATOR AUDIT LOG
# ============================================================

def create_administrator_audit_log(
    cursor,
    user_id,
    admin_data
):

    new_values = {
        "user_id": user_id,
        "username": admin_data["username"],
        "account_status": "Active",
        "authorization_role": "Admin",
        "creation_method": "Initial Database Setup"
    }

    cursor.execute("""
        INSERT INTO audit_logs (
            performed_by,
            target_user_id,
            action,
            entity_type,
            entity_id,
            old_values,
            new_values
        )
        VALUES (
            NULL,
            %s,
            %s,
            %s,
            %s,
            NULL,
            %s
        )
    """, (
        user_id,
        "INITIAL_ADMIN_CREATED",
        "User",
        user_id,
        json.dumps(new_values)
    ))

    print("Administrator creation audit log recorded")


# ============================================================
# ADMINISTRATOR CREATION VALIDATION
# ============================================================

def validate_created_administrator(
    cursor,
    user_id
):

    cursor.execute("""
        SELECT COUNT(*)
        FROM users u

        JOIN user_profiles up
          ON up.user_id = u.id

        JOIN user_preferences pref
          ON pref.user_id = u.id

        JOIN user_roles ur
          ON ur.user_id = u.id

        JOIN roles r
          ON r.id = ur.role_id

        WHERE u.id = %s
          AND u.account_status = 'Active'
          AND u.session_version = 1
          AND r.name = 'Admin'
    """, (
        user_id,
    ))

    valid_administrator = (
        cursor.fetchone()[0] == 1
    )

    if not valid_administrator:

        raise AdministratorCreationError(
            "Administrator account validation failed."
        )

    print("Administrator account validation completed")


# ============================================================
# INITIAL ADMINISTRATOR CREATION
# ============================================================

def create_initial_administrator():

    conn = None
    cursor = None
    acquired_locks = []

    admin_data = None

    try:

        print()
        print("=" * 60)
        print("ACM DASHBOARD")
        print("INITIAL ADMINISTRATOR CREATION")
        print("=" * 60)
        print()

        # ----------------------------------------
        # Require an interactive terminal
        # ----------------------------------------

        if (
            not sys.stdin.isatty()
            or not sys.stdout.isatty()
        ):

            raise AdministratorCreationError(
                "Administrator creation requires "
                "an interactive terminal."
            )

        # ----------------------------------------
        # Connect to database
        # ----------------------------------------

        print("Connecting to database...")

        conn = get_connection()
        cursor = conn.cursor()

        validate_database_target(cursor)

        validate_administrator_storage_engines(
            cursor
        )

        # ----------------------------------------
        # Preliminary initialization checks
        # ----------------------------------------

        validate_initial_admin_creation(cursor)

        role_id = get_admin_role_id(cursor)

        validate_admin_permissions(
            cursor,
            role_id
        )

        # End preliminary read-only transaction.

        conn.rollback()

        print(
            "Database is eligible for initial "
            "administrator creation."
        )

        # ----------------------------------------
        # Collect administrator information
        # ----------------------------------------

        admin_data = (
            collect_administrator_information()
        )

        # ----------------------------------------
        # Require explicit confirmation
        # ----------------------------------------

        if not confirm_administrator_creation(
            admin_data
        ):

            print()
            print(
                "Administrator creation cancelled. "
                "No account was created."
            )

            return False

        # ----------------------------------------
        # Acquire database setup lock
        # ----------------------------------------
        #
        # Prevent administrator creation from running
        # concurrently with database migrations.
        #
        # ----------------------------------------

        acquire_migration_lock(
            cursor,
            DATABASE_SETUP_LOCK,
            timeout=60
        )

        acquired_locks.append(
            DATABASE_SETUP_LOCK
        )

        # ----------------------------------------
        # Acquire administrator creation lock
        # ----------------------------------------

        acquire_migration_lock(
            cursor,
            ADMIN_CREATION_LOCK,
            timeout=60
        )

        acquired_locks.append(
            ADMIN_CREATION_LOCK
        )

        print()
        print("Administrator creation locks acquired")

        # End any transaction opened while
        # acquiring locks. MySQL advisory locks
        # remain held by the connection.

        conn.rollback()

        # ----------------------------------------
        # Begin dedicated creation transaction
        # ----------------------------------------

        conn.start_transaction()

        # ----------------------------------------
        # Repeat security checks under locks
        # ----------------------------------------

        validate_database_target(cursor)

        validate_administrator_storage_engines(
            cursor
        )

        validate_initial_admin_creation(cursor)

        role_id = get_admin_role_id(cursor)

        validate_admin_permissions(
            cursor,
            role_id
        )

        validate_unique_account(
            cursor,
            admin_data["username"],
            admin_data["email"]
        )

        # ----------------------------------------
        # Create administrator account
        # ----------------------------------------

        user_id = create_user_account(
            cursor,
            admin_data
        )

        # ----------------------------------------
        # Create administrator profile
        # ----------------------------------------

        create_user_profile(
            cursor,
            user_id,
            admin_data
        )

        # ----------------------------------------
        # Create administrator preferences
        # ----------------------------------------

        create_user_preferences(
            cursor,
            user_id
        )

        # ----------------------------------------
        # Assign Admin authorization role
        # ----------------------------------------

        assign_admin_role(
            cursor,
            user_id,
            role_id
        )

        # ----------------------------------------
        # Record administrative audit log
        # ----------------------------------------

        create_administrator_audit_log(
            cursor,
            user_id,
            admin_data
        )

        # ----------------------------------------
        # Validate completed administrator
        # ----------------------------------------

        validate_created_administrator(
            cursor,
            user_id
        )

        # ----------------------------------------
        # Permanently record initialization
        # ----------------------------------------

        record_initial_admin_creation(
            cursor
        )

        # ----------------------------------------
        # Commit all administrator records
        # ----------------------------------------

        conn.commit()

        print()
        print("=" * 60)
        print("INITIAL ADMINISTRATOR CREATED SUCCESSFULLY")
        print("=" * 60)

        print(f"User ID: {user_id}")

        print(
            f"Username: {admin_data['username']}"
        )

        print(
            f"Email: {admin_data['email']}"
        )

        print("Authorization role: Admin")
        print("Account status: Active")

        print()
        print(
            "Initial administrator creation "
            "has been permanently recorded."
        )

        print(
            "This script can now be excluded "
            "from the deployed application."
        )

        print()

        return True

    except (
        KeyboardInterrupt,
        EOFError,
        GetPassWarning
    ):

        if conn is not None and conn.is_connected():

            conn.rollback()

        print()
        print(
            "Administrator creation cancelled "
            "or secure terminal input unavailable."
        )

        return False

    except Exception as error:

        if conn is not None and conn.is_connected():

            conn.rollback()

        print()
        print("=" * 60)
        print("ADMINISTRATOR CREATION FAILED")
        print("=" * 60)

        if isinstance(
            error,
            AdministratorCreationError
        ):

            print(f"Error: {error}")

        else:

            # Avoid printing raw database exceptions
            # that could contain sensitive information.

            print(
                f"Error type: "
                f"{type(error).__name__}"
            )

            error_number = getattr(
                error,
                "errno",
                None
            )

            if error_number is not None:

                print(
                    f"Database error number: "
                    f"{error_number}"
                )

        print(
            "Any uncommitted administrator changes "
            "were rolled back."
        )

        print(
            "If the connection failed during commit, "
            "verify the database initialization record "
            "before taking further action."
        )

        print()

        return False

    finally:

        # Remove the password hash from the
        # administrator information dictionary.

        if admin_data is not None:

            admin_data.pop(
                "password_hash",
                None
            )

        # ----------------------------------------
        # Release advisory locks in reverse order
        # ----------------------------------------

        if (
            cursor is not None
            and conn is not None
            and conn.is_connected()
        ):

            for lock_name in reversed(
                acquired_locks
            ):

                try:

                    release_migration_lock(
                        cursor,
                        lock_name
                    )

                except Exception:

                    print(
                        "Warning: Unable to release "
                        "a database lock explicitly."
                    )

        # ----------------------------------------
        # Close database resources
        # ----------------------------------------

        try:

            if cursor is not None:

                cursor.close()

        finally:

            if conn is not None:

                conn.close()

                print("Database connection closed")


# ============================================================
# MAIN EXECUTION
# ============================================================

if __name__ == "__main__":

    success = create_initial_administrator()

    sys.exit(0 if success else 1)


# ============================================================
# END OF INITIAL ADMINISTRATOR CREATION
# ============================================================
