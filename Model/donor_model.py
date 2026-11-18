from dataclasses import dataclass
from datetime import date
from Database.database import get_connection

DONOR_TYPES = ["individual", "business", "organization", "church"]
DONATION_TYPES = ["money", "food", "supplies", "other"]


@dataclass
class Donor:
    name: str
    donor_type: str = "individual"
    email: str | None = None
    phone: str | None = None
    id: int | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO donors (name, donor_type, email, phone)
                VALUES (%s, %s, %s, %s)
            """, (self.name, self.donor_type, self.email, self.phone))
            conn.commit()
            self.id = cursor.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_all(search="", donor_type=None, sort="recent"):
        """Every donor with their number of donations, total, and last date."""
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            query = """
                SELECT
                    d.id,
                    d.name,
                    d.donor_type AS donorType,
                    d.email,
                    d.phone,
                    COUNT(n.id) AS donationCount,
                    COALESCE(SUM(n.amount), 0) AS totalAmount,
                    MAX(n.donation_date) AS lastDonation
                FROM donors d
                LEFT JOIN donations n ON n.donor_id = d.id
                WHERE 1 = 1
            """
            params = []

            if search:
                query += " AND (d.name LIKE %s OR d.email LIKE %s)"
                pattern = f"%{search}%"
                params.extend([pattern, pattern])

            if donor_type:
                query += " AND d.donor_type = %s"
                params.append(donor_type)

            query += " GROUP BY d.id, d.name, d.donor_type, d.email, d.phone"

            if sort == "amount":
                query += " ORDER BY totalAmount DESC, d.name"
            elif sort == "name":
                query += " ORDER BY d.name"
            else:
                query += " ORDER BY MAX(n.donation_date) IS NULL, MAX(n.donation_date) DESC, d.name"

            cursor.execute(query, tuple(params))
            return cursor.fetchall()
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_by_id(donor_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, name, donor_type AS donorType, email, phone, created_at AS createdAt
                FROM donors
                WHERE id = %s
            """, (donor_id,))
            return cursor.fetchone()
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_donations(donor_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, donation_date AS date, donation_type AS donationType,
                       amount, description
                FROM donations
                WHERE donor_id = %s
                ORDER BY donation_date DESC, id DESC
            """, (donor_id,))
            return cursor.fetchall()
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def add_donation(donor_id, donation_date, donation_type, amount, description=None):
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO donations (donor_id, donation_date, donation_type, amount, description)
                VALUES (%s, %s, %s, %s, %s)
            """, (donor_id, donation_date, donation_type, amount, description))
            conn.commit()
            return cursor.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def get_stats():
        """Totals for the stat cards, including this week, month, and quarter."""
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    (SELECT COUNT(*) FROM donors) AS totalDonors,
                    COUNT(*) AS totalDonations,
                    COALESCE(SUM(amount), 0) AS totalAmount,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 7 DAY
                                      THEN amount END), 0) AS lastWeek,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 1 MONTH
                                      THEN amount END), 0) AS lastMonth,
                    COALESCE(SUM(CASE WHEN donation_date >= CURDATE() - INTERVAL 3 MONTH
                                      THEN amount END), 0) AS lastQuarter
                FROM donations
            """)
            return cursor.fetchone()
        finally:
            cursor.close()
            conn.close()
