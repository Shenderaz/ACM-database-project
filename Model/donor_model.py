from dataclasses import dataclass, asdict
from datetime import date
from Database.database import get_connection

# Columns we write to (everything except the auto-generated id)
TABLE_FIELDS = [
    "name", "email", "phone", "preferred_contact", "amount_donated",
    "last_donation_date", "grant_awarded", "resources_donated", "status",
]


@dataclass
class Donor:
    name: str
    preferred_contact: str              # 'email' | 'phone'
    email: str | None = None
    phone: str | None = None
    amount_donated: int = 0
    last_donation_date: date | None = None
    grant_awarded: int = 0
    resources_donated: str | None = None
    status: str = "new"                 # 'new' | 'active' | 'lapsed'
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
                    f"INSERT INTO donors ({cols}) VALUES ({marks})", values
                )
                self.id = cursor.lastrowid
            else:
                sets = ", ".join(f"{f} = %s" for f in TABLE_FIELDS)
                cursor.execute(
                    f"UPDATE donors SET {sets} WHERE id = %s", values + [self.id]
                )
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()

    def to_dict(self):
        d = asdict(self)
        if isinstance(d["last_donation_date"], date):
            d["last_donation_date"] = d["last_donation_date"].isoformat()
        return d

    @staticmethod
    def get_all(status=None, search=""):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            query = "SELECT * FROM donors WHERE 1 = 1"
            params = []

            if status:
                query += " AND status = %s"
                params.append(status)

            if search:
                query += " AND (name LIKE %s OR email LIKE %s)"
                pattern = f"%{search}%"
                params.extend([pattern, pattern])

            query += " ORDER BY name"
            cursor.execute(query, tuple(params))
            return [Donor(**row) for row in cursor.fetchall()]

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(donor_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT * FROM donors WHERE id = %s", (donor_id,))
            row = cursor.fetchone()
            return Donor(**row) if row else None

        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def delete(donor_id):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("DELETE FROM donors WHERE id = %s", (donor_id,))
            conn.commit()
            return cursor.rowcount > 0

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()
            conn.close()
