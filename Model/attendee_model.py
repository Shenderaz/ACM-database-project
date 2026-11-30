from dataclasses import dataclass
from Database.database import get_connection
from Model.user_model import User, user_cursor


@dataclass
class Attendee:
    personal_identifier: str
    preferred_contact: str
    entry_type: str
    email: str | None = None
    phone: str | None = None
    age: int | None = None
    gender: str | None = None
    id: int | None = None
    user_id: int | None = None

    @staticmethod
    def validate_attendee_id(attendee_id):
        if type(attendee_id) is not int or attendee_id <= 0:
            raise ValueError("Attendee ID must be a positive integer.")
        return attendee_id

    def save(self, connection=None):
        if self.user_id is not None:
            raise ValueError("Save the attendee before linking an account.")

        if not isinstance(self.preferred_contact, str):
            raise ValueError("Preferred contact must be email or phone.")

        preferred_contact = self.preferred_contact.lower()

        if preferred_contact not in ("email", "phone"):
            raise ValueError("Preferred contact must be email or phone.")

        if self.entry_type not in ("Staff Entry", "Survey"):
            raise ValueError("Entry type must be Staff Entry or Survey.")

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("""
                INSERT INTO attendees (
                    personal_identifier,
                    email,
                    phone,
                    preferred_contact,
                    age,
                    gender,
                    entry_type
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                self.personal_identifier,
                self.email,
                self.phone,
                preferred_contact,
                self.age,
                self.gender,
                self.entry_type
            ))

            self.id = cursor.lastrowid

    @staticmethod
    def get_all(entry_type=None, search="", sort="newest", connection=None):
        with user_cursor(connection=connection, dictionary=True) as cursor:
            query = """
                SELECT
                    id,
                    personal_identifier AS personalIdentifier,
                    email,
                    phone,
                    preferred_contact AS preferredContact,
                    age,
                    gender,
                    entry_type AS entryType,
                    user_id AS userId
                FROM attendees
                WHERE 1 = 1
            """

            params = []

            if entry_type and entry_type != "All":
                query += " AND entry_type = %s"
                params.append(entry_type)

            if search:
                query += """
                    AND (
                        personal_identifier LIKE %s
                        OR email LIKE %s
                        OR phone LIKE %s
                    )
                """
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern])

            if sort == "oldest":
                query += " ORDER BY id ASC"
            elif sort == "name":
                query += " ORDER BY personal_identifier ASC"
            elif sort == "age":
                query += " ORDER BY age DESC"
            else:
                query += " ORDER BY id DESC"

            cursor.execute(query, tuple(params))
            return cursor.fetchall()

    @staticmethod
    def get_by_id(attendee_id, connection=None):
        Attendee.validate_attendee_id(attendee_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    id,
                    personal_identifier AS personalIdentifier,
                    email,
                    phone,
                    preferred_contact AS preferredContact,
                    age,
                    gender,
                    entry_type AS entryType,
                    user_id AS userId
                FROM attendees
                WHERE id = %s
            """, (attendee_id,))

            return cursor.fetchone()

    @staticmethod
    def get_entry_types():
        return [
            {"id": "Staff Entry", "name": "Staff Entry"},
            {"id": "Survey", "name": "Survey"}
        ]

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return all attendee records linked to the account."""

        User.validate_user_id(user_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    id,
                    personal_identifier AS personalIdentifier,
                    email,
                    phone,
                    preferred_contact AS preferredContact,
                    age,
                    gender,
                    entry_type AS entryType,
                    user_id AS userId
                FROM attendees
                WHERE user_id = %s
                ORDER BY id
            """, (user_id,))

            return cursor.fetchall()

    @staticmethod
    def link_user(attendee_id, user_id, connection=None):
        """Link an unassigned attendee. Logic must authorize and verify ownership."""

        Attendee.validate_attendee_id(attendee_id)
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
                FROM attendees
                WHERE id = %s
                FOR UPDATE
                """,
                (attendee_id,)
            )

            attendee = cursor.fetchone()

            if attendee is None:
                return False

            if attendee[0] == user_id:
                return True

            if attendee[0] is not None:
                raise ValueError("Attendee is already linked to another account.")

            cursor.execute(
                """
                UPDATE attendees
                SET user_id = %s
                WHERE id = %s
                """,
                (user_id, attendee_id)
            )

            return True

    @staticmethod
    def unlink_user(attendee_id, user_id, connection=None):
        """Remove only the expected account link. Logic must authorize the caller."""

        Attendee.validate_attendee_id(attendee_id)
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
                UPDATE attendees
                SET user_id = NULL
                WHERE id = %s AND user_id = %s
                """,
                (attendee_id, user_id)
            )

            return cursor.rowcount > 0
