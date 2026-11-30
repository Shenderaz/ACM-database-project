import os
import shutil
import subprocess

from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv


# ============================================================
# CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

BACKUP_DIRECTORY = PROJECT_ROOT / "backups"

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "3306")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_NAME = os.getenv("DB_NAME", "acm_database")


# ============================================================
# LOCATE MYSQLDUMP
# ============================================================

def find_mysqldump():

    executable = shutil.which("mysqldump")

    if executable:
        return executable

    search_directories = [
        Path("C:/Program Files/MySQL"),
        Path("C:/Program Files (x86)/MySQL")
    ]

    for directory in search_directories:

        if not directory.exists():
            continue

        for executable in directory.rglob("mysqldump.exe"):

            if executable.is_file():
                return str(executable)

    raise FileNotFoundError(
        "Unable to locate mysqldump.exe. "
        "Check your MySQL installation."
    )


# ============================================================
# CREATE DATABASE BACKUP
# ============================================================

def backup_database():

    if not DB_USER or DB_PASSWORD is None:

        raise RuntimeError(
            "Database credentials are missing from .env."
        )

    executable = find_mysqldump()

    BACKUP_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    backup_file = (
        BACKUP_DIRECTORY
        / f"{DB_NAME}_{timestamp}.sql"
    )

    temporary_file = backup_file.with_suffix(
        ".sql.partial"
    )

    environment = os.environ.copy()

    environment["MYSQL_PWD"] = DB_PASSWORD

    command = [
        executable,
        "--host", DB_HOST,
        "--port", DB_PORT,
        "--user", DB_USER,
        "--single-transaction",
        "--quick",
        "--no-tablespaces",
        "--routines",
        "--triggers",
        "--events",
        "--databases",
        DB_NAME
    ]

    print("=" * 60)
    print("ACM DATABASE BACKUP")
    print("=" * 60)

    print(f"Database: {DB_NAME}")
    print(f"MySQL utility: {executable}")
    print(f"Destination: {backup_file}")
    print("\nCreating database backup...")

    try:

        with temporary_file.open("wb") as output:

            result = subprocess.run(
                command,
                stdout=output,
                stderr=subprocess.PIPE,
                env=environment,
                check=False
            )

        if result.returncode != 0:

            error = result.stderr.decode(
                "utf-8",
                errors="replace"
            )

            raise RuntimeError(
                f"Database backup failed:\n{error}"
            )

        if temporary_file.stat().st_size == 0:

            raise RuntimeError(
                "The generated backup is empty."
            )

        temporary_file.replace(backup_file)

        size = backup_file.stat().st_size

        print("\nBackup completed successfully.")
        print(f"File: {backup_file}")
        print(f"Size: {size:,} bytes")

        return backup_file

    except Exception:

        temporary_file.unlink(missing_ok=True)

        raise


# ============================================================
# SCRIPT ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:

        backup_database()

    except Exception as error:

        print(f"\nERROR: {error}")

        raise SystemExit(1)