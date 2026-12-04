from dataclasses import dataclass, asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from Database.database import get_connection
from Model.user_model import User, user_cursor

# Allowed values (match the ENUMs in schema.sql)
DONOR_STATUSES = ["active", "lapsed"]
CONTACT_METHODS = ["email", "phone"]
DONATION_TYPES = ["money", "food", "supplies", "other"]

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
    amount_donated: Decimal = Decimal("0.00")
    last_donation_date: date | None = None
    grant_awarded: int = 0
    resources_donated: str | None = None
    status: str = "active"
    id: int | None = None
    user_id: int | None = None

    @staticmethod
    def validate_amount(amount, *, cumulative=False):
        """Normalize currency without silently rounding fractional cents."""
        if isinstance(amount, bool) or not isinstance(amount, (Decimal, int, float, str)):
            raise ValueError("Donation amount must be numeric.")
        try:
            value = Decimal(str(amount))
            maximum = Decimal("9999999999999.99" if cumulative else "99999999.99")
            if not value.is_finite() or value < 0 or value > maximum:
                raise ValueError("Donation amount is outside the supported range.")
            normalized = value.quantize(Decimal("0.01"))
            if normalized != value:
                raise ValueError("Donation amount cannot contain fractional cents.")
            return normalized
        except InvalidOperation as error:
            raise ValueError("Invalid donation amount.") from error

    @staticmethod
    def validate_donor_id(donor_id):
        if type(donor_id) is not int or donor_id <= 0:
            raise ValueError("Donor ID must be a positive integer.")
        return donor_id

    def save(self, connection=None):
        """INSERT when id is None, otherwise UPDATE. Account links are separate."""
        values = [getattr(self, "name" if f == "fullname" else f) for f in TABLE_FIELDS]
        values[TABLE_FIELDS.index("amount_donated")] = self.validate_amount(self.amount_donated, cumulative=True)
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
        d["amount_donated"] = format(self.validate_amount(self.amount_donated, cumulative=True), ".2f")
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

    # ---------- Donors page helpers (donation history) ----------

    @staticmethod
    def get_page_rows(search="", status=None, sort="recent", connection=None):
        """Donors with their donation count, for the Donors page table."""
        with user_cursor(connection=connection, dictionary=True) as cursor:
            query = """
                SELECT
                    d.id,
                    d.fullname AS name,
                    d.email,
                    d.phone,
                    d.status,
                    d.preferred_contact AS preferredContact,
                    d.amount_donated AS totalAmount,
                    d.last_donation_date AS lastDonation,
                    COUNT(n.id) AS donationCount
                FROM donors d
                LEFT JOIN donations n ON n.donor_id = d.id
                WHERE 1 = 1
            """
            params = []

            if search:
                query += " AND (d.fullname LIKE %s OR d.email LIKE %s)"
                pattern = f"%{search}%"
                params.extend([pattern, pattern])

            if status:
                query += " AND d.status = %s"
                params.append(status)

            query += """
                GROUP BY d.id, d.fullname, d.email, d.phone, d.status,
                         d.preferred_contact, d.amount_donated, d.last_donation_date
            """

            if sort == "amount":
                query += " ORDER BY d.amount_donated DESC, d.fullname"
            elif sort == "name":
                query += " ORDER BY d.fullname"
            else:
                query += " ORDER BY d.last_donation_date IS NULL, d.last_donation_date DESC, d.fullname"

            cursor.execute(query, tuple(params))
            return cursor.fetchall()

    @staticmethod
    def get_donations(donor_id, connection=None):
        Donor.validate_donor_id(donor_id)
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT id, donation_date AS date, donation_type AS donationType,
                       amount, description
                FROM donations
                WHERE donor_id = %s
                ORDER BY donation_date DESC, id DESC
            """, (donor_id,))
            return cursor.fetchall()

    @staticmethod
    def add_donation(donor_id, donation_date, donation_type, amount,
                     description=None, connection=None):
        """Save one gift and keep the donor's running total and last date up to date."""
        Donor.validate_donor_id(donor_id)
        if donation_type not in DONATION_TYPES:
            raise ValueError("Invalid donation type.")
        amount = Donor.validate_amount(amount)

        with user_cursor(connection=connection, write=True) as cursor:
            # Lock the parent first, avoiding concurrent total updates and
            # checking overflow before inserting the donation history row.
            cursor.execute(
                "SELECT amount_donated FROM donors WHERE id = %s FOR UPDATE",
                (donor_id,)
            )
            donor = cursor.fetchone()
            if donor is None:
                raise ValueError("Donor not found.")
            Donor.validate_amount(Decimal(donor[0]) + amount, cumulative=True)

            cursor.execute("""
                INSERT INTO donations (donor_id, donation_date, donation_type, amount, description)
                VALUES (%s, %s, %s, %s, %s)
            """, (donor_id, donation_date, donation_type, amount, description))
            new_id = cursor.lastrowid

            cursor.execute("""
                UPDATE donors
                SET amount_donated = amount_donated + %s,
                    last_donation_date = GREATEST(COALESCE(last_donation_date, %s), %s),
                    status = 'active'
                WHERE id = %s
            """, (amount, donation_date, donation_date, donor_id))

            return new_id

    @staticmethod
    def get_stats(connection=None):
        """Totals for the stat cards, including the last week, month, and quarter."""
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    (SELECT COUNT(*) FROM donors) AS totalDonors,
                    (SELECT COALESCE(SUM(amount_donated), 0) FROM donors) AS totalAmount,
                    COUNT(*) AS totalDonations,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 7 DAY
                                      THEN amount END), 0) AS lastWeek,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 1 MONTH
                                      THEN amount END), 0) AS lastMonth,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 3 MONTH
                                      THEN amount END), 0) AS lastQuarter
                FROM donations
            """)
            return cursor.fetchone()
