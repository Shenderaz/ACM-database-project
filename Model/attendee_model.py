
from dataclasses import dataclass
from Database.database import get_connection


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

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()

        try:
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
                self.preferred_contact,
                self.age,
                self.gender,
                self.entry_type
            ))

            conn.commit()
            self.id = cursor.lastrowid

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_all(entry_type=None, search="", sort="newest"):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = """
                SELECT
                    id,
                    personal_identifier AS personalIdentifier,
                    email,
                    phone,
                    preferred_contact AS preferredContact,
                    age,
                    gender,
                    entry_type AS entryType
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

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(attendee_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    id,
                    personal_identifier AS personalIdentifier,
                    email,
                    phone,
                    preferred_contact AS preferredContact,
                    age,
                    gender,
                    entry_type AS entryType
                FROM attendees
                WHERE id = %s
            """, (attendee_id,))

            return cursor.fetchone()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_entry_types():
        return [
            {"id": "Staff Entry", "name": "Staff Entry"},
            {"id": "Survey", "name": "Survey"}
        ]
