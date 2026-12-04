from dataclasses import dataclass
from datetime import date, timedelta
from Database.database import get_connection
from Model.user_model import User, user_cursor

# Allowed values (match the ENUMs in schema.sql)
CONTACT_METHODS = ["email", "phone"]
ENTRY_TYPES = ["Staff Entry", "Survey"]
GENDERS = ["Female", "Male", "Non-binary", "Prefer not to say"]

# Columns shared by every attendee SELECT
SELECT_COLUMNS = """
    id,
    personal_identifier AS personalIdentifier,
    name,
    email,
    phone,
    preferred_contact AS preferredContact,
    age,
    gender,
    entry_type AS entryType,
    volunteer_interest AS volunteerInterest,
    first_shared_at AS firstSharedAt,
    user_id AS userId
"""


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
    name: str | None = None
    volunteer_interest: bool = False
    first_shared_at: date | None = None

    def validate(self):
        """Check the values before writing. Returns the normalized preferred contact."""
        if not isinstance(self.personal_identifier, str) or not self.personal_identifier.strip():
            raise ValueError("Identifier is required.")

        if not isinstance(self.preferred_contact, str):
            raise ValueError("Preferred contact must be email or phone.")

        preferred_contact = self.preferred_contact.lower()

        if preferred_contact not in CONTACT_METHODS:
            raise ValueError("Preferred contact must be email or phone.")

        if self.entry_type not in ENTRY_TYPES:
            raise ValueError("Entry type must be Staff Entry or Survey.")

        if self.age is not None and (type(self.age) is not int or self.age <= 0):
            raise ValueError("Age must be a positive whole number.")

        if self.name is not None and (not isinstance(self.name, str) or len(self.name) > 150):
            raise ValueError("Invalid attendee name.")
        if type(self.volunteer_interest) is not bool:
            raise ValueError("Volunteer interest must be a boolean.")
        if self.first_shared_at is not None and (type(self.first_shared_at) is not date or self.first_shared_at.year < 1000):
            raise ValueError("Invalid first-shared date.")
        return preferred_contact

    @staticmethod
    def validate_attendee_id(attendee_id):
        if type(attendee_id) is not int or attendee_id <= 0:
            raise ValueError("Attendee ID must be a positive integer.")
        return attendee_id

    def save(self, connection=None):
        if self.user_id is not None:
            raise ValueError("Save the attendee before linking an account.")

        preferred_contact = self.validate()

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("""
                INSERT INTO attendees (
                    personal_identifier,
                    name,
                    email,
                    phone,
                    preferred_contact,
                    age,
                    gender,
                    entry_type,
                    volunteer_interest,
                    first_shared_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                self.personal_identifier,
                self.name,
                self.email,
                self.phone,
                preferred_contact,
                self.age,
                self.gender,
                self.entry_type,
                self.volunteer_interest,
                self.first_shared_at
            ))

            self.id = cursor.lastrowid

    def update(self, connection=None):
        """Save changes to an existing attendee. The account link is not changed here."""
        Attendee.validate_attendee_id(self.id)
        preferred_contact = self.validate()

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("""
                UPDATE attendees
                SET
                    personal_identifier = %s,
                    name = %s,
                    email = %s,
                    phone = %s,
                    preferred_contact = %s,
                    age = %s,
                    gender = %s,
                    entry_type = %s,
                    volunteer_interest = %s,
                    first_shared_at = %s
                WHERE id = %s
            """, (
                self.personal_identifier,
                self.name,
                self.email,
                self.phone,
                preferred_contact,
                self.age,
                self.gender,
                self.entry_type,
                self.volunteer_interest,
                self.first_shared_at,
                self.id
            ))

    @staticmethod
    def delete(attendee_id, connection=None):
        Attendee.validate_attendee_id(attendee_id)

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("DELETE FROM attendees WHERE id = %s", (attendee_id,))
            return cursor.rowcount > 0

    @staticmethod
    def get_stats(connection=None):
        """Totals for the summary cards on the attendees page."""
        month_start = date.today().replace(day=1)
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    COUNT(*) AS totalProfiles,
                    COALESCE(SUM(volunteer_interest), 0) AS totalVolunteerInterest,
                    COALESCE(SUM(this_month), 0) AS profilesThisMonth,
                    COALESCE(SUM(this_month AND volunteer_interest), 0) AS volunteerInterest,
                    COALESCE(SUM(this_month AND entry_type = 'Survey'), 0) AS viaSurvey,
                    COALESCE(SUM(this_month AND entry_type = 'Staff Entry'), 0) AS staffEntry,
                    (
                        SELECT COUNT(*)
                        FROM events
                        WHERE event_date >= %s AND event_date < %s
                    ) AS eventsThisMonth
                FROM (
                    SELECT
                        volunteer_interest,
                        entry_type,
                        COALESCE(first_shared_at >= %s AND first_shared_at < %s, 0) AS this_month
                    FROM attendees
                ) a
            """, (month_start, next_month, month_start, next_month))
            row = cursor.fetchone()
            return {key: int(value or 0) for key, value in row.items()}

    @staticmethod
    def get_all(entry_type=None, search="", sort="newest", connection=None):
        with user_cursor(connection=connection, dictionary=True) as cursor:
            query = f"""
                SELECT {SELECT_COLUMNS}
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
                        OR name LIKE %s
                        OR email LIKE %s
                        OR phone LIKE %s
                    )
                """
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern, pattern])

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
            cursor.execute(f"""
                SELECT {SELECT_COLUMNS}
                FROM attendees
                WHERE id = %s
            """, (attendee_id,))

            return cursor.fetchone()

    @staticmethod
    def get_entry_types():
        return [{"id": entry_type, "name": entry_type} for entry_type in ENTRY_TYPES]

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return all attendee records linked to the account."""

        User.validate_user_id(user_id)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(f"""
                SELECT {SELECT_COLUMNS}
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
