from datetime import date
from decimal import Decimal

from Model.user_model import user_cursor
from Model.donor_model import DONATION_TYPES

MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]

# Per-month values; each one is also totalled for the whole year.
MONTHLY_FIELDS = (
    "events", "attendance", "volunteers", "volunteerHours",
    "itemsDistributed", "moneyDonated", "gifts", "donors",
)


class Statistics:
    """Read-only monthly totals calculated from the other pages' tables.

    Everything is grouped by calendar month, January to December, for
    one year at a time. Cancelled events are left out of every count.
    """

    @staticmethod
    def get_year_range(year):
        """Return (start, end) for a calendar year. End is exclusive."""
        return date(year, 1, 1), date(year + 1, 1, 1)

    @staticmethod
    def get_years(today=None, connection=None):
        """Years that can be shown, newest first.

        Runs from the year of the oldest event or donation to whichever is
        later: this year or the year of the latest scheduled event.
        """
        current = (today or date.today()).year

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    (SELECT MIN(event_date) FROM events) AS firstEvent,
                    (SELECT MIN(donation_date) FROM donations) AS firstDonation,
                    (SELECT MAX(event_date) FROM events) AS lastEvent
            """)
            row = cursor.fetchone()

        firsts = [d.year for d in (row["firstEvent"], row["firstDonation"]) if d]
        first = min(firsts + [current])
        last = max([current] + ([row["lastEvent"].year] if row["lastEvent"] else []))
        return list(range(last, first - 1, -1))

    @staticmethod
    def _empty_month(number):
        month = {field: 0 for field in MONTHLY_FIELDS}
        month["moneyDonated"] = Decimal("0.00")
        month["month"] = number
        month["name"] = MONTHS[number - 1]
        return month

    @staticmethod
    def get_year(year, connection=None):
        """
        Monthly statistics for one calendar year.

        Returns:
            months         12 dicts, January first, with MONTHLY_FIELDS
            totals         MONTHLY_FIELDS for the whole year; donors counts
                           each donor once even if they gave in many months
            eventsByType   {event type name: [12 monthly event counts]}
            giftsByType    {donation type: [12 monthly gift counts]}
            current        today's record counts; those tables have no
                           created date, so they do not change with the year
        """
        start, end = Statistics.get_year_range(year)
        params = (start, end)
        months = [Statistics._empty_month(n) for n in range(1, 13)]

        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute("""
                SELECT
                    MONTH(event_date) AS month,
                    COUNT(*) AS events,
                    COALESCE(SUM(attendance), 0) AS attendance,
                    COALESCE(SUM(volunteers), 0) AS volunteers,
                    COALESCE(SUM(volunteer_hours), 0) AS volunteerHours
                FROM events
                WHERE event_date >= %s AND event_date < %s
                  AND status <> 'cancelled'
                GROUP BY MONTH(event_date)
            """, params)
            for row in cursor.fetchall():
                target = months[row.pop("month") - 1]
                # MySQL returns SUM of INT columns as Decimal
                target.update({k: int(v) for k, v in row.items()})

            cursor.execute("""
                SELECT MONTH(e.event_date) AS month, t.name, COUNT(*) AS total
                FROM events e
                JOIN event_types t ON t.id = e.type_id
                WHERE e.event_date >= %s AND e.event_date < %s
                  AND e.status <> 'cancelled'
                GROUP BY MONTH(e.event_date), t.name
                ORDER BY t.name
            """, params)
            events_by_type = {}
            for row in cursor.fetchall():
                counts = events_by_type.setdefault(row["name"], [0] * 12)
                counts[row["month"] - 1] = int(row["total"])

            # Donated items only, the same as the Inventory page
            cursor.execute("""
                SELECT
                    MONTH(e.event_date) AS month,
                    COALESCE(SUM(ei.quantity_distributed), 0) AS total
                FROM event_inventory ei
                JOIN events e ON e.id = ei.event_id
                JOIN inventory i ON i.id = ei.inventory_id
                WHERE i.inventory_type = 'donated'
                  AND e.event_date >= %s AND e.event_date < %s
                  AND e.status <> 'cancelled'
                GROUP BY MONTH(e.event_date)
            """, params)
            for row in cursor.fetchall():
                months[row["month"] - 1]["itemsDistributed"] = int(row["total"])

            gifts_by_type = {kind: [0] * 12 for kind in DONATION_TYPES}
            cursor.execute("""
                SELECT
                    MONTH(donation_date) AS month,
                    donation_type AS kind,
                    COUNT(*) AS gifts,
                    COALESCE(SUM(amount), 0) AS amount
                FROM donations
                WHERE donation_date >= %s AND donation_date < %s
                GROUP BY MONTH(donation_date), donation_type
            """, params)
            for row in cursor.fetchall():
                target = months[row["month"] - 1]
                target["gifts"] += int(row["gifts"])
                target["moneyDonated"] += row["amount"]
                counts = gifts_by_type.setdefault(row["kind"], [0] * 12)
                counts[row["month"] - 1] = int(row["gifts"])

            cursor.execute("""
                SELECT MONTH(donation_date) AS month,
                       COUNT(DISTINCT donor_id) AS donors
                FROM donations
                WHERE donation_date >= %s AND donation_date < %s
                GROUP BY MONTH(donation_date)
            """, params)
            for row in cursor.fetchall():
                months[row["month"] - 1]["donors"] = int(row["donors"])

            totals = {
                field: sum(m[field] for m in months)
                for field in MONTHLY_FIELDS
            }
            cursor.execute("""
                SELECT COUNT(DISTINCT donor_id) AS donors
                FROM donations
                WHERE donation_date >= %s AND donation_date < %s
            """, params)
            totals["donors"] = int(cursor.fetchone()["donors"])

            cursor.execute("""
                SELECT
                    (SELECT COUNT(*) FROM volunteers
                     WHERE status = 'active') AS activeVolunteers,
                    (SELECT COUNT(*) FROM donors) AS totalDonors,
                    (SELECT COUNT(*) FROM attendees) AS attendeesRegistered
            """)
            current = {k: int(v) for k, v in cursor.fetchone().items()}

        return {
            "year": year,
            "months": months,
            "totals": totals,
            "eventsByType": events_by_type,
            "giftsByType": gifts_by_type,
            "current": current,
        }
