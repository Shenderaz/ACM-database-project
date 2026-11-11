from dataclasses import dataclass
from datetime import date
from Database.database import get_connection

@dataclass
class Event:
    type_id: int
    location: str
    event_date: date
    id: int | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT INTO events
                    (type_id, location, event_date)
                VALUES (%s, %s, %s)
            """, (
                self.type_id,
                self.location,
                self.event_date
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
    def get_all(type_id=None, status=None, search="", sort="newest"):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = """
                SELECT
                    e.id,
                    e.type_id,
                    e.location,
                    e.event_date AS date,
                    e.status,
                    e.status AS statusSlug,
                    e.attendance,
                    e.volunteers,
                    e.volunteer_hours AS volunteerHours,
                    e.impact,
                    t.name AS typeName,
                    t.slug AS typeSlug
                FROM events e
                JOIN event_types t
                    ON e.type_id = t.id
                WHERE 1 = 1
            """

            params = []

            if type_id:
                query += " AND e.type_id = %s"
                params.append(type_id)

            if status:
                query += " AND e.status = %s"
                params.append(status)

            if search:
                query += """
                    AND (
                        e.location LIKE %s
                        OR e.impact LIKE %s
                        OR t.name LIKE %s
                    )
                """
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern])

            if sort == "oldest":
                query += " ORDER BY e.event_date ASC, e.id ASC"
            else:
                query += " ORDER BY e.event_date DESC, e.id DESC"

            cursor.execute(query, tuple(params))
            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_types():
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT id, name, slug
                FROM event_types
                ORDER BY name
            """)
            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(event_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    e.id,
                    e.type_id,
                    e.location,
                    e.event_date AS date,
                    e.status,
                    e.attendance,
                    e.volunteers,
                    e.volunteer_hours AS volunteerHours,
                    e.impact,
                    t.name AS typeName
                FROM events e
                JOIN event_types t
                    ON e.type_id = t.id
                WHERE e.id = %s
            """, (event_id,))
            return cursor.fetchone()

        finally:
            cursor.close()
            conn.close()