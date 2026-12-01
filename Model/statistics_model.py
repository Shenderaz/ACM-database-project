from datetime import date
from Model.user_model import user_cursor

# Values match the reporting period options in statistics.html
PERIODS = [
    {"id": "all-time", "name": "All time"},
    {"id": "this-month", "name": "This month"},
    {"id": "this-year", "name": "This year"},
    {"id": "last-year", "name": "Last year"},
]


class Statistics:
    """Read-only totals calculated from the other pages' tables."""

    @staticmethod
    def get_date_range(period, today=None):
        """Return (start, end). End is exclusive; all-time has no limits."""
        today = today or date.today()

        if period == "all-time":
            return None, None

        if period == "this-month":
            start = today.replace(day=1)
            if today.month == 12:
                return start, date(today.year + 1, 1, 1)
            return start, date(today.year, today.month + 1, 1)

        if period == "this-year":
            return date(today.year, 1, 1), date(today.year + 1, 1, 1)

        if period == "last-year":
            return date(today.year - 1, 1, 1), date(today.year, 1, 1)

        raise ValueError("Invalid reporting period.")

    @staticmethod
    def _date_filter(column, start, end):
        # column is always a fixed name from this file, never user input
        if start is None:
            return "", ()
        return f" AND {column} >= %s AND {column} < %s", (start, end)

    @staticmethod
    def get_overview(period="all-time", today=None, connection=None):
        """
        Totals for the Community Overview cards.

        Event, hour, donation and distribution totals follow the period.
        People counts are always all-time because those tables have no
        created date.

        moneyDonated is None when the donations table does not exist.
        """
        start, end = Statistics.get_date_range(period, today)
        event_filter, params = Statistics._date_filter("e.event_date", start, end)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(f"""
                SELECT
                    COUNT(*) AS totalEvents,
                    COALESCE(SUM(e.attendance), 0) AS totalAttendance,
                    COALESCE(SUM(e.volunteer_hours), 0) AS volunteerHours
                FROM events e
                WHERE 1 = 1 {event_filter}
            """, params)
            # MySQL returns SUM of INT columns as Decimal
            overview = {k: int(v) for k, v in cursor.fetchone().items()}

            # Donated items only, the same as the Inventory page
            cursor.execute(f"""
                SELECT COALESCE(SUM(ei.quantity_distributed), 0) AS total
                FROM event_inventory ei
                JOIN events e ON e.id = ei.event_id
                JOIN inventory i ON i.id = ei.inventory_id
                WHERE i.inventory_type = 'donated' {event_filter}
            """, params)
            overview["itemsDistributed"] = int(cursor.fetchone()["total"])

            cursor.execute("""
                SELECT
                    (SELECT COUNT(*) FROM volunteers
                     WHERE status = 'active') AS activeVolunteers,
                    (SELECT COUNT(*) FROM donors) AS totalDonors,
                    (SELECT COUNT(*) FROM attendees) AS attendeesRegistered
            """)
            overview.update(cursor.fetchone())

            overview["moneyDonated"] = Statistics._money_donated(
                cursor, start, end
            )

            return overview

    @staticmethod
    def _money_donated(cursor, start, end):
        cursor.execute("""
            SELECT COUNT(*) AS found
            FROM information_schema.tables
            WHERE table_schema = DATABASE()
              AND table_name = 'donations'
        """)
        if not cursor.fetchone()["found"]:
            return None

        donation_filter, params = Statistics._date_filter(
            "donation_date", start, end
        )
        cursor.execute(f"""
            SELECT COALESCE(SUM(amount), 0) AS total
            FROM donations
            WHERE 1 = 1 {donation_filter}
        """, params)
        return cursor.fetchone()["total"]

    @staticmethod
    def get_attendance_by_event(period="all-time", today=None, connection=None):
        """Events with attendance recorded, oldest first, for the chart."""
        start, end = Statistics.get_date_range(period, today)
        event_filter, params = Statistics._date_filter("e.event_date", start, end)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute(f"""
                SELECT
                    e.id,
                    t.name AS typeName,
                    e.location,
                    e.event_date AS date,
                    e.attendance
                FROM events e
                JOIN event_types t ON t.id = e.type_id
                WHERE e.attendance IS NOT NULL {event_filter}
                ORDER BY e.event_date, e.id
            """, params)
            return cursor.fetchall()
