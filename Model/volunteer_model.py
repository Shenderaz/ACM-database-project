from dataclasses import dataclass, asdict
from Database.database import get_connection
from Model.user_model import User, user_cursor


# Columns written to the database
# Excludes the auto-generated id and separately managed user_id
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
    user_id: int | None = None

    @staticmethod
    def validate_volunteer_id(volunteer_id):
        if type(volunteer_id) is not int or volunteer_id <= 0:
            raise ValueError("Volunteer ID must be a positive integer.")
        return volunteer_id

    def save(self, connection=None):
        """Insert a new volunteer or update an existing one."""

        values = [
            getattr(self, field)
            for field in TABLE_FIELDS
        ]

        if not isinstance(self.preferred_contact, str):
            raise ValueError("Preferred contact must be email or phone.")

        values[TABLE_FIELDS.index("preferred_contact")] = (
            self.preferred_contact.lower()
        )

        if values[TABLE_FIELDS.index("preferred_contact")] not in ("email", "phone"):
            raise ValueError("Preferred contact must be email or phone.")

        if self.status not in ("active", "inactive", "pending"):
            raise ValueError("Volunteer status must be active, inactive or pending.")

        with user_cursor(connection=connection, write=True) as cursor:
            if self.id is None:
                if self.user_id is not None:
                    raise ValueError("Save the volunteer before linking an account.")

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
                self.validate_volunteer_id(self.id)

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

            return self.id

    def to_dict(self):
        """Convert the volunteer object into a dictionary."""
        return asdict(self)

    @staticmethod
    def get_all(status=None, search="", connection=None):
        """Retrieve volunteers with optional status and search filters."""

        with user_cursor(connection=connection, dictionary=True) as cursor:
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

    @staticmethod
    def get_by_id(volunteer_id, connection=None):
        """Retrieve one volunteer by ID."""

        Volunteer.validate_volunteer_id(volunteer_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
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

    @staticmethod
    def delete(volunteer_id, connection=None):
        """Delete a volunteer by ID."""

        Volunteer.validate_volunteer_id(volunteer_id)

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(
                """
                DELETE FROM volunteers
                WHERE id = %s
                """,
                (volunteer_id,)
            )

            deleted = cursor.rowcount > 0

            return deleted

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return all volunteer records linked to the account."""

        User.validate_user_id(user_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM volunteers
                WHERE user_id = %s
                ORDER BY id
                """,
                (user_id,)
            )

            return [
                Volunteer(**row)
                for row in cursor.fetchall()
            ]

    @staticmethod
    def link_user(volunteer_id, user_id, connection=None):
        """Link an unassigned volunteer. Logic must authorize and verify ownership."""

        Volunteer.validate_volunteer_id(volunteer_id)
        User.validate_user_id(user_id)

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(
                """
                SELECT account_status
                FROM users
                WHERE id = %s
                FOR UPDATE
                """,
                (user_id,)
            )

            account = cursor.fetchone()

            if account is None or account[0] != "Active":
                raise ValueError("An active user account is required.")

            cursor.execute(
                """
                SELECT user_id
                FROM volunteers
                WHERE id = %s
                FOR UPDATE
                """,
                (volunteer_id,)
            )

            volunteer = cursor.fetchone()

            if volunteer is None:
                return False

            if volunteer[0] == user_id:
                return True

            if volunteer[0] is not None:
                raise ValueError("Volunteer is already linked to another account.")

            cursor.execute(
                """
                UPDATE volunteers
                SET user_id = %s
                WHERE id = %s
                """,
                (user_id, volunteer_id)
            )

            return True

    @staticmethod
    def unlink_user(volunteer_id, user_id, connection=None):
        """Remove only the expected account link. Logic must authorize the caller."""

        Volunteer.validate_volunteer_id(volunteer_id)
        User.validate_user_id(user_id)

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(
                """
                SELECT id
                FROM users
                WHERE id = %s
                FOR UPDATE
                """,
                (user_id,)
            )

            if cursor.fetchone() is None:
                return False

            cursor.execute(
                """
                UPDATE volunteers
                SET user_id = NULL
                WHERE id = %s AND user_id = %s
                """,
                (volunteer_id, user_id)
            )

            return cursor.rowcount > 0
