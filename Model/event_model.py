from dataclasses import dataclass
from datetime import date
from database import get_connection

@dataclass
class Event:
    type_id: int
    location: str
    event_date: date
    id: int | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()
        # Insert the event into the database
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
    def get_all():
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT * FROM events")
            return cursor.fetchall()

        finally:
            cursor.close()
            conn.close()