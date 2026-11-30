from dataclasses import dataclass, asdict
from datetime import date
from Database.database import get_connection
from Model.user_model import User, user_cursor

# Columns we write to (everything except the auto-generated id)
TABLE_FIELDS = [
    "fullname", "email", "phone", "preferred_contact", "amount_donated",
    "last_donation_date", "grant_awarded", "resources_donated", "status",
]


@dataclass
class Donor:
    name: str
    preferred_contact: str              
    email: str | None = None
    phone: str | None = None
    amount_donated: int = 0
    last_donation_date: date | None = None
    grant_awarded: int = 0
    resources_donated: str | None = None
    status: str = "active"
    id: int | None = None
    user_id: int | None = None

    @staticmethod
    def validate_donor_id(donor_id):
        if type(donor_id) is not int or donor_id <= 0:
            raise ValueError("Donor ID must be a positive integer.")
        return donor_id

    def save(self, connection=None):
        """INSERT when id is None, otherwise UPDATE. Account links are separate."""
        values = [getattr(self, "name" if f == "fullname" else f) for f in TABLE_FIELDS]
        values[TABLE_FIELDS.index("preferred_contact")] = self.preferred_contact.lower()
        if values[TABLE_FIELDS.index("preferred_contact")] not in ("email", "phone"):
            raise ValueError("Preferred contact must be email or phone.")
        if self.status not in ("active", "lapsed"):
            raise ValueError("Donor status must be active or lapsed.")

        with user_cursor(connection=connection, write=True) as cursor:
            if self.id is None:
                if self.user_id is not None:
                    raise ValueError("Save the donor before linking an account.")
                cols = ", ".join(TABLE_FIELDS)
                marks = ", ".join(["%s"] * len(TABLE_FIELDS))
                cursor.execute(
                    f"INSERT INTO donors ({cols}) VALUES ({marks})", values
                )
                self.id = cursor.lastrowid
            else:
                self.validate_donor_id(self.id)
                sets = ", ".join(f"{f} = %s" for f in TABLE_FIELDS)
                cursor.execute(
                    f"UPDATE donors SET {sets} WHERE id = %s", values + [self.id]
                )

    def to_dict(self):
        d = asdict(self)
        if isinstance(d["last_donation_date"], date):
            d["last_donation_date"] = d["last_donation_date"].isoformat()
        return d

    @staticmethod
    def get_all(status=None, search="", connection=None):
        with user_cursor(connection=connection, dictionary=True) as cursor:
            query = "SELECT id, fullname AS name, email, phone, preferred_contact, amount_donated, last_donation_date, grant_awarded, resources_donated, status, user_id FROM donors WHERE 1 = 1"
            params = []

            if status:
                query += " AND status = %s"
                params.append(status)

            if search:
                query += " AND (fullname LIKE %s OR email LIKE %s)"
                pattern = f"%{search}%"
                params.extend([pattern, pattern])

            query += " ORDER BY fullname"
            cursor.execute(query, tuple(params))
            return [Donor(**row) for row in cursor.fetchall()]

    @staticmethod
    def get_by_id(donor_id, connection=None):
        Donor.validate_donor_id(donor_id)
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("SELECT id, fullname AS name, email, phone, preferred_contact, amount_donated, last_donation_date, grant_awarded, resources_donated, status, user_id FROM donors WHERE id = %s", (donor_id,))
            row = cursor.fetchone()
            return Donor(**row) if row else None

    @staticmethod
    def delete(donor_id, connection=None):
        Donor.validate_donor_id(donor_id)
        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("DELETE FROM donors WHERE id = %s", (donor_id,))
            return cursor.rowcount > 0

    @staticmethod
    def get_by_user_id(user_id, connection=None):
        """Return all donor records linked to the account."""
        User.validate_user_id(user_id)
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(
                "SELECT id, fullname AS name, email, phone, preferred_contact, amount_donated, last_donation_date, grant_awarded, resources_donated, status, user_id FROM donors WHERE user_id = %s ORDER BY id", (user_id,)
            )
            return [Donor(**row) for row in cursor.fetchall()]

    @staticmethod
    def link_user(donor_id, user_id, connection=None):
        """Link an unassigned donor. Logic must authorize and verify ownership."""
        Donor.validate_donor_id(donor_id)
        User.validate_user_id(user_id)
        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(
                "SELECT account_status FROM users WHERE id = %s FOR UPDATE",
                (user_id,)
            )
            account = cursor.fetchone()
            if account is None or account[0] != "Active":
                raise ValueError("An active user account is required.")

            cursor.execute(
                "SELECT user_id FROM donors WHERE id = %s FOR UPDATE", (donor_id,)
            )
            donor = cursor.fetchone()
            if donor is None:
                return False
            if donor[0] == user_id:
                return True
            if donor[0] is not None:
                raise ValueError("Donor is already linked to another account.")

            cursor.execute(
                "UPDATE donors SET user_id = %s WHERE id = %s", (user_id, donor_id)
            )
            return True

    @staticmethod
    def unlink_user(donor_id, user_id, connection=None):
        """Remove only the expected account link. Logic must authorize the caller."""
        Donor.validate_donor_id(donor_id)
        User.validate_user_id(user_id)
        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(
                "SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,)
            )
            if cursor.fetchone() is None:
                return False
            cursor.execute(
                "UPDATE donors SET user_id = NULL WHERE id = %s AND user_id = %s",
                (donor_id, user_id)
            )
            return cursor.rowcount > 0
