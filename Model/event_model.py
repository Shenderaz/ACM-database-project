from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from Database.database import get_connection


@dataclass
class Event:
    type_id: int
    location: str
    event_date: date
    id: int | None = None

    status: str = "upcoming"
    attendance: int | None = None
    volunteers: int = 0
    event_budget: int = 0
    volunteers_needed: int = 0
    volunteer_hours: int = 0
    impact: str | None = None

    money_donated: Decimal = Decimal("0.00")
    current_budget: Decimal = Decimal("0.00")
    current_costs: Decimal = Decimal("0.00")
    total_donation_count: int = 0

    dietary_restrictions: str | None = None
    food_preferences: str | None = None

    def save(self):
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT INTO events (
                    type_id,
                    location,
                    event_date,
                    status,
                    attendance,
                    volunteers,
                    event_budget,
                    volunteers_needed,
                    volunteer_hours,
                    impact,
                    money_donated,
                    current_budget,
                    current_costs,
                    total_donation_count,
                    dietary_restrictions,
                    food_preferences
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
            """, (
                self.type_id,
                self.location,
                self.event_date,
                self.status,
                self.attendance,
                self.volunteers,
                self.event_budget,
                self.volunteers_needed,
                self.volunteer_hours,
                self.impact,
                self.money_donated,
                self.current_budget,
                self.current_costs,
                self.total_donation_count,
                self.dietary_restrictions,
                self.food_preferences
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
                    e.event_budget AS eventBudget,
                    e.volunteers_needed AS volunteersNeeded,
                    e.volunteer_hours AS volunteerHours,
                    e.impact,
                    e.money_donated AS moneyDonated,
                    e.current_budget AS currentBudget,
                    e.current_costs AS currentCosts,
                    e.total_donation_count AS totalDonationCount,
                    e.dietary_restrictions AS dietaryRestrictions,
                    e.food_preferences AS foodPreferences,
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
                    e.status AS statusSlug,
                    e.attendance,
                    e.volunteers,
                    e.event_budget AS eventBudget,
                    e.volunteers_needed AS volunteersNeeded,
                    e.volunteer_hours AS volunteerHours,
                    e.impact,
                    e.money_donated AS moneyDonated,
                    e.current_budget AS currentBudget,
                    e.current_costs AS currentCosts,
                    e.total_donation_count AS totalDonationCount,
                    e.dietary_restrictions AS dietaryRestrictions,
                    e.food_preferences AS foodPreferences,
                    t.name AS typeName,
                    t.slug AS typeSlug
                FROM events e
                JOIN event_types t
                    ON e.type_id = t.id
                WHERE e.id = %s
            """, (event_id,))

            return cursor.fetchone()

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

