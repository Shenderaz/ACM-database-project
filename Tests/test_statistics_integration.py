import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g

from Controller.routes import statistics_routes
from Controller.routes.statistics_routes import statistics_bp
from Model.event_model import Event
from Model.statistics_model import MONTHLY_FIELDS, Statistics
from Tests import test_operational_integration as operational


class StatisticsYearRangeTests(unittest.TestCase):

    def test_year_range(self):
        self.assertEqual(
            Statistics.get_year_range(2026),
            (date(2026, 1, 1), date(2027, 1, 1))
        )


def fake_year(year):
    months = [Statistics._empty_month(n) for n in range(1, 13)]
    months[0]["moneyDonated"] = Decimal("10.50")
    totals = {field: 0 for field in MONTHLY_FIELDS}
    totals["moneyDonated"] = Decimal("10.50")
    return {
        "year": year,
        "months": months,
        "totals": totals,
        "eventsByType": {},
        "giftsByType": {"money": [0] * 12, "food": [0] * 12},
        "current": {
            "activeVolunteers": 1, "totalDonors": 2, "attendeesRegistered": 3,
        },
    }


class StatisticsRouteTests(unittest.TestCase):

    def setUp(self):
        # The page is Admin-only: sign in a fake Admin for each request.
        app = Flask(__name__)
        @app.before_request
        def sign_in():
            g.identity = SimpleNamespace(user_id=1, session_version=1)

        app.register_blueprint(statistics_bp, url_prefix="/statistics")
        self.client = app.test_client()

        for patcher in (
            patch.object(statistics_routes, "require_admin"),
            patch.object(Statistics, "get_years", return_value=[2026, 2025]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    @patch.object(Statistics, "get_year", side_effect=fake_year)
    def test_data(self, get_year):
        response = self.client.get("/statistics/data?year=2025")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["year"], 2025)
        self.assertEqual(len(response.json["months"]), 12)
        self.assertEqual(response.json["months"][0]["moneyDonated"], "10.50")
        self.assertEqual(response.json["totals"]["moneyDonated"], "10.50")
        self.assertEqual(
            [s["name"] for s in response.json["giftsByType"]],
            ["money", "food"]
        )
        get_year.assert_called_once_with(2025)

    @patch.object(statistics_routes, "date")
    @patch.object(Statistics, "get_year", side_effect=fake_year)
    def test_defaults_to_this_year(self, get_year, today):
        today.today.return_value = date(2026, 3, 1)

        self.client.get("/statistics/data")

        get_year.assert_called_once_with(2026)

    def test_invalid_year(self):
        for path in ("/statistics/", "/statistics/data"):
            for year in ("bad", "1999"):
                with self.subTest(path=path, year=year):
                    response = self.client.get(f"{path}?year={year}")
                    self.assertEqual(response.status_code, 400)

    def test_view_choice(self):
        app = Flask(__name__)
        for query, expected in (
            ("", "events"),
            ("?view=giving", "giving"),
            ("?view=all", "all"),
            ("?view=unknown", "events"),
        ):
            with self.subTest(query=query), app.test_request_context(query):
                self.assertEqual(statistics_routes.get_view(), expected)

    def test_requires_sign_in(self):
        app = Flask(__name__)
        app.register_blueprint(statistics_bp, url_prefix="/statistics")

        response = app.test_client().get("/statistics/data")

        self.assertEqual(response.status_code, 401)

    def test_groups_format_values(self):
        stats = fake_year(2026)
        stats["totals"]["attendance"] = 1234
        values = {
            m["key"]: m["value"]
            for group in statistics_routes.build_groups(stats)
            for m in group["metrics"]
        }
        self.assertEqual(values["totals.attendance"], "1,234")
        self.assertEqual(values["totals.moneyDonated"], "$10.50")
        self.assertEqual(values["current.activeVolunteers"], "1")


class StatisticsIntegrationTests(operational.OperationalIntegrationTestBase):

    # A far-future year keeps other test records out of the results.
    YEAR = 2990

    def add_event(self, event_date, attendance, hours, status="completed"):
        event = Event(
            type_id=self.type_id,
            location=f"Statistics {self.identifier}",
            event_date=event_date,
            attendance=attendance,
            volunteer_hours=hours
        )
        event.save(connection=self.connection)
        self.cursor.execute(
            "UPDATE events SET status = %s WHERE id = %s", (status, event.id)
        )
        return event

    def year(self, year=YEAR):
        return Statistics.get_year(year, connection=self.connection)

    def add_donor(self):
        self.cursor.execute("""
            INSERT INTO donors (fullname, preferred_contact)
            VALUES (%s, 'email')
        """, (self.identifier,))
        return self.cursor.lastrowid

    def test_events_are_grouped_by_month(self):
        self.add_event(date(2990, 6, 1), 10, 1)
        self.add_event(date(2990, 6, 30), None, 2)
        self.add_event(date(2990, 7, 1), 30, 4)
        self.add_event(date(2990, 7, 2), 99, 9, status="cancelled")
        self.add_event(date(2989, 12, 31), 50, 8)

        result = self.year()
        june, july = result["months"][5], result["months"][6]

        self.assertEqual(len(result["months"]), 12)
        self.assertEqual(
            (june["events"], june["attendance"], june["volunteerHours"]),
            (2, 10, 3)
        )
        self.assertEqual(
            (july["events"], july["attendance"], july["volunteerHours"]),
            (1, 30, 4)
        )
        self.assertEqual(result["months"][0]["events"], 0)
        self.assertEqual(result["totals"]["events"], 3)
        self.assertEqual(result["totals"]["attendance"], 40)

        type_counts = next(iter(result["eventsByType"].values()))
        self.assertEqual(type_counts[5:7], [2, 1])

        self.assertEqual(self.year(2989)["months"][11]["attendance"], 50)

    def test_empty_year_is_zero(self):
        result = self.year()
        for field in MONTHLY_FIELDS:
            with self.subTest(field=field):
                self.assertEqual(result["totals"][field], 0)

    def test_only_donated_items_are_counted(self):
        event = self.add_event(date(2990, 6, 1), 1, 0)

        for kind in ("donated", "general"):
            self.cursor.execute("""
                INSERT INTO inventory
                    (item_code, item_name, category, inventory_type)
                VALUES (%s, 'Item', '["Other"]', %s)
            """, (kind[0] + self.identifier, kind))
            self.cursor.execute("""
                INSERT INTO event_inventory (
                    event_id, inventory_id,
                    quantity_allocated, quantity_distributed
                )
                VALUES (%s, %s, 5, 3)
            """, (event.id, self.cursor.lastrowid))

        result = self.year()
        self.assertEqual(result["months"][5]["itemsDistributed"], 3)
        self.assertEqual(result["totals"]["itemsDistributed"], 3)

    def test_donations_are_grouped_by_month(self):
        first, second = self.add_donor(), self.add_donor()

        for donor_id, day, kind, amount in (
            (first, "2990-06-30", "money", "10.25"),
            (first, "2990-07-01", "food", "5.50"),
            (second, "2990-07-15", "money", "1.00"),
            (first, "2991-01-01", "money", "99.00"),
        ):
            self.cursor.execute("""
                INSERT INTO donations
                    (donor_id, donation_date, donation_type, amount)
                VALUES (%s, %s, %s, %s)
            """, (donor_id, day, kind, amount))

        result = self.year()
        june, july = result["months"][5], result["months"][6]

        self.assertEqual(june["moneyDonated"], Decimal("10.25"))
        self.assertEqual(july["moneyDonated"], Decimal("6.50"))
        self.assertEqual((june["donors"], july["donors"]), (1, 2))
        self.assertEqual((june["gifts"], july["gifts"]), (1, 2))
        self.assertEqual(result["giftsByType"]["food"][6], 1)
        self.assertEqual(result["totals"]["moneyDonated"], Decimal("16.75"))
        # The first donor gave in two months but is counted once.
        self.assertEqual(result["totals"]["donors"], 2)

    def test_years_cover_recorded_data(self):
        self.add_event(date(2990, 6, 1), 1, 0)
        years = Statistics.get_years(
            today=date(2026, 5, 1), connection=self.connection
        )
        self.assertEqual(years[0], 2990)
        self.assertIn(2026, years)
        self.assertEqual(years, sorted(years, reverse=True))


if __name__ == "__main__":
    unittest.main()
