from dataclasses import dataclass, asdict
from Database.database import get_connection


# Columns written to the database
# Excludes the auto-generated id
TABLE_FIELDS = [
    "fullname",
    "email",
    "phone",
    "preferred_contact",
    "age",
    "gender",
    "event_preferences",
    "hours_contributed",
    "events_participated",
    "status",
]


@dataclass
class Volunteer:
    fullname: str
    preferred_contact: str
    email: str | None = None
    phone: str | None = None
    age: int | None = None
    gender: str | None = None
    event_preferences: str | None = None
    hours_contributed: int = 0
    events_participated: int = 0
    status: str = "pending"
    id: int | None = None

    def save(self):
        """Insert a new volunteer or update an existing one."""

        conn = get_connection()
        cursor = conn.cursor()

        values = [
            getattr(self, field)
            for field in TABLE_FIELDS
        ]

        try:
            if self.id is None:
                # Insert new volunteer
                columns = ", ".join(TABLE_FIELDS)
                placeholders = ", ".join(
                    ["%s"] * len(TABLE_FIELDS)
                )

                query = f"""
                    INSERT INTO volunteers ({columns})
                    VALUES ({placeholders})
                """

                cursor.execute(query, tuple(values))
                self.id = cursor.lastrowid

            else:
                # Update existing volunteer
                assignments = ", ".join(
                    f"{field} = %s"
                    for field in TABLE_FIELDS
                )

                query = f"""
                    UPDATE volunteers
                    SET {assignments}
                    WHERE id = %s
                """

                cursor.execute(
                    query,
                    tuple(values) + (self.id,)
                )

            conn.commit()
            return self.id

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    def to_dict(self):
        """Convert the volunteer object into a dictionary."""
        return asdict(self)

    @staticmethod
    def get_all(status=None, search=""):
        """Retrieve volunteers with optional status and search filters."""

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = """
                SELECT *
                FROM volunteers
                WHERE 1 = 1
            """

            params = []

            if status and status.lower() != "all":
                query += " AND LOWER(status) = LOWER(%s)"
                params.append(status)

            if search:
                query += """
                    AND (
                        fullname LIKE %s
                        OR email LIKE %s
                        OR event_preferences LIKE %s
                    )
                """

                pattern = f"%{search}%"
                params.extend([
                    pattern,
                    pattern,
                    pattern
                ])

            query += " ORDER BY fullname ASC"

            cursor.execute(query, tuple(params))

            rows = cursor.fetchall()

            return [
                Volunteer(**row)
                for row in rows
            ]

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(volunteer_id):
        """Retrieve one volunteer by ID."""

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute(
                """
                SELECT *
                FROM volunteers
                WHERE id = %s
                """,
                (volunteer_id,)
            )

            row = cursor.fetchone()

            if row is None:
                return None

            return Volunteer(**row)

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def delete(volunteer_id):
        """Delete a volunteer by ID."""

        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                DELETE FROM volunteers
                WHERE id = %s
                """,
                (volunteer_id,)
            )

            deleted = cursor.rowcount > 0

            conn.commit()

            return deleted

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

