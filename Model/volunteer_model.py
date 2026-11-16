from dataclasses import dataclass, asdict
from Database.database import get_connection

# Columns we write to (everything except the auto-generated id)
TABLE_FIELDS = [
    "name", "email", "phone", "preferred_contact", "age", "gender",
    "event_preferences", "hours_contributed", "events_participated", "status",
]


@dataclass
class Volunteer:
    name: str
    preferred_contact: str              # 'email' | 'phone'
    email: str | None = None
    phone: str | None = None
    age: int | None = None
    gender: str | None = None
    event_preferences: str | None = None
    hours_contributed: int = 0
    events_participated: int = 0
    status: str = "new"                 # 'new' | 'active' | 'inactive'
    id: int | None = None

    def save(self):
        """INSERT when id is None, otherwise UPDATE."""
        conn = get_connection()
        cursor = conn.cursor()
        values = [getattr(self, f) for f in TABLE_FIELDS]

        try:
            if self.id is None:
                cols = ", ".join(TABLE_FIELDS)
                marks = ", ".join(["%s"] * len(TABLE_FIELDS))
                cursor.execute(
                    f"INSERT INTO volunteers ({cols}) VALUES ({marks})", values
                )
                self.id = cursor.lastrowid
            else:
                sets = ", ".join(f"{f} = %s" for f in TABLE_FIELDS)
                cursor.execute(
                    f"UPDATE volunteers SET {sets} WHERE id = %s",
                    values + [self.id],
                )
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def get_all(status=None, search=""):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = "SELECT * FROM volunteers WHERE 1 = 1"
            params = []

            if status:
                query += " AND status = %s"
                params.append(status)

            if search:
                query += """
                    AND (name LIKE %s OR email LIKE %s OR event_preferences LIKE %s)
                """
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern])

            query += " ORDER BY name"
            cursor.execute(query, tuple(params))
            return [Volunteer(**row) for row in cursor.fetchall()]

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(volunteer_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT * FROM volunteers WHERE id = %s", (volunteer_id,))
            row = cursor.fetchone()
            return Volunteer(**row) if row else None

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def delete(volunteer_id):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("DELETE FROM volunteers WHERE id = %s", (volunteer_id,))
            conn.commit()
            return cursor.rowcount > 0

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()
