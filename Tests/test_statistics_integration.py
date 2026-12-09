import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g

from Controller.routes import statistics_routes
from Controller.routes.statistics_routes import statistics_bp
from Logic.logic_utils import AuthenticationError, AuthorizationError
from Logic.logic_utils import AuthorizationError
from Model.event_model import Event
from Model.statistics_model import Statistics
from Tests import test_operational_integration as operational


class StatisticsDateRangeTests(unittest.TestCase):

    def test_ranges(self):
        today = date(2026, 12, 15)
        expected = {
            "all-time": (None, None),
            "this-month": (date(2026, 12, 1), date(2027, 1, 1)),
            "this-year": (date(2026, 1, 1), date(2027, 1, 1)),
            "last-year": (date(2025, 1, 1), date(2026, 1, 1)),
        }
        for period, dates in expected.items():
            with self.subTest(period=period):
                self.assertEqual(Statistics.get_date_range(period, today), dates)

        self.assertEqual(
            Statistics.get_date_range("this-month", date(2028, 2, 29)),
            (date(2028, 2, 1), date(2028, 3, 1))
        )

    def test_invalid_period(self):
        with self.assertRaises(ValueError):
            Statistics.get_date_range("forever")


class StatisticsRouteTests(unittest.TestCase):

    OVERVIEW = {
        "totalEvents": 2, "totalAttendance": 1234, "volunteerHours": 5,
        "itemsDistributed": 6, "activeVolunteers": 7, "totalDonors": 8,
        "attendeesRegistered": 9, "moneyDonated": Decimal("10.50"),
    }

    def setUp(self):
        # The page is Admin-only: sign in a fake Admin for each request.
        self.identity = SimpleNamespace(user_id=1, session_version=1)
        app = Flask(__name__)
        app.config["TESTING"] = True
        self.identity = SimpleNamespace(user_id=7, session_version=3)

        @app.before_request
        def load_test_identity():
            g.identity = self.identity

        app.before_request(lambda: setattr(g, "identity", self.identity))
        app.register_blueprint(statistics_bp, url_prefix="/statistics")
        self.client = app.test_client()

        authorization = patch(
            "Controller.routes.statistics_routes.require_admin"
        )
        self.require_admin = authorization.start()
        self.addCleanup(authorization.stop)
        self.require_admin.return_value = self.identity

        admin_check = patch.object(statistics_routes, "require_admin")
        self.require_admin = admin_check.start()
        self.addCleanup(admin_check.stop)

    @patch.object(Statistics, "get_attendance_by_event")
    @patch.object(Statistics, "get_overview")
    def test_data(self, overview, attendance):
        overview.return_value = dict(self.OVERVIEW)
        attendance.return_value = [{"id": 1, "date": date(2026, 1, 2)}]

        response = self.client.get("/statistics/data?period=this-year")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["overview"]["moneyDonated"], "10.50")
        self.assertEqual(
            response.json["attendanceByEvent"][0]["date"], "2026-01-02"
        )
        overview.assert_called_once_with("this-year")
        attendance.assert_called_once_with("this-year")
        self.require_admin.assert_called_once_with(
            7, 3, "statistics.view_internal"
        )

    @patch.object(Statistics, "get_attendance_by_event")
    @patch.object(Statistics, "get_overview")
    def test_invalid_period(self, overview, attendance):
        for path in ("/statistics/", "/statistics/data"):
            with self.subTest(path=path):
                self.require_admin.reset_mock()
                response = self.client.get(path + "?period=bad")
                self.assertEqual(response.status_code, 400)
                self.require_admin.assert_called_once_with(
                    7, 3, "statistics.view_internal"
                )
        overview.assert_not_called()
        attendance.assert_not_called()

    @patch("Controller.routes.statistics_routes.render_template")
    @patch.object(Statistics, "get_overview")
    def test_index(self, overview, render):
        overview.return_value = dict(self.OVERVIEW)
        render.return_value = "Statistics"

        response = self.client.get("/statistics/?period=this-month")

        self.assertEqual(response.status_code, 200)
        overview.assert_called_once_with("this-month")
        self.require_admin.assert_called_once_with(
            7, 3, "statistics.view_internal"
        )
        self.assertEqual(render.call_args.args, ("statistics.html",))
        self.assertEqual(render.call_args.kwargs["selectedPeriod"], "this-month")

    def assert_denied(self, status, check_permission=True):
        with patch.object(Statistics, "get_overview") as overview, \
                patch.object(Statistics, "get_attendance_by_event") as attendance:
            for path in ("/statistics/", "/statistics/data"):
                for query in ("", "?period=bad"):
                    with self.subTest(path=path, query=query):
                        self.require_admin.reset_mock()
                        response = self.client.get(path + query)
                        self.assertEqual(response.status_code, status)
                        if check_permission:
                            self.require_admin.assert_called_once_with(
                                7, 3, "statistics.view_internal"
                            )
                        else:
                            self.require_admin.assert_not_called()
            overview.assert_not_called()
            attendance.assert_not_called()

    def test_unauthenticated(self):
        self.identity = None
        self.assert_denied(401, check_permission=False)

    def test_invalid_session(self):
        self.require_admin.side_effect = AuthenticationError("Invalid session.")
        self.assert_denied(401)

    def test_insufficient_permissions(self):
        self.require_admin.side_effect = AuthorizationError("Access denied.")
        self.assert_denied(403)

    def test_requires_sign_in(self):
        self.identity = None
        response = self.client.get("/statistics/")
        self.assertEqual(response.status_code, 401)
        self.require_admin.assert_not_called()

    def test_non_admin_is_forbidden(self):
        self.require_admin.side_effect = AuthorizationError("denied")
        response = self.client.get("/statistics/")
        self.assertEqual(response.status_code, 403)
        self.require_admin.assert_called_once_with(
            1, 1, "statistics.view_internal"
        )

    def test_requires_sign_in(self):
        self.identity = None
        response = self.client.get("/statistics/")
        self.assertEqual(response.status_code, 401)
        self.require_admin.assert_not_called()

    def test_non_admin_is_forbidden(self):
        self.require_admin.side_effect = AuthorizationError("denied")
        response = self.client.get("/statistics/")
        self.assertEqual(response.status_code, 403)
        self.require_admin.assert_called_once_with(
            1, 1, "statistics.view_internal"
        )


class StatisticsIntegrationTests(operational.OperationalIntegrationTestBase):

    # A far-future date keeps other test records out of the period.
    TODAY = date(2990, 6, 15)

    def add_event(self, event_date, attendance, hours):
        event = Event(
            type_id=self.type_id,
            location=f"Statistics {self.identifier}",
            event_date=event_date,
            attendance=attendance,
            volunteer_hours=hours
        )
        event.save(connection=self.connection)
        return event

    def overview(self, period):
        return Statistics.get_overview(
            period, today=self.TODAY, connection=self.connection
        )

    def test_event_totals_follow_period(self):
        self.add_event(date(2990, 6, 1), 10, 1)
        self.add_event(date(2990, 6, 30), None, 2)
        self.add_event(date(2990, 7, 1), 30, 4)
        self.add_event(date(2989, 12, 31), 50, 8)

        expected = {
            "this-month": (2, 10, 3),
            "this-year": (3, 40, 7),
            "last-year": (1, 50, 8),
        }
        for period, totals in expected.items():
            with self.subTest(period=period):
                result = self.overview(period)
                self.assertEqual((
                    result["totalEvents"],
                    result["totalAttendance"],
                    result["volunteerHours"]
                ), totals)

        rows = Statistics.get_attendance_by_event(
            "this-year", today=self.TODAY, connection=self.connection
        )
        self.assertEqual([r["attendance"] for r in rows], [10, 30])

    def test_empty_period_is_zero(self):
        result = self.overview("this-month")
        self.assertEqual(result["totalEvents"], 0)
        self.assertEqual(result["totalAttendance"], 0)
        self.assertEqual(result["itemsDistributed"], 0)

    def test_people_counts(self):
        before = self.overview("this-month")

        for status in ("active", "inactive"):
            self.cursor.execute("""
                INSERT INTO volunteers (fullname, preferred_contact, status)
                VALUES (%s, 'email', %s)
            """, (self.identifier, status))
        self.cursor.execute("""
            INSERT INTO donors (fullname, preferred_contact)
            VALUES (%s, 'email')
        """, (self.identifier,))
        self.cursor.execute("""
            INSERT INTO attendees
                (personal_identifier, preferred_contact, entry_type)
            VALUES (%s, 'email', 'Survey')
        """, (self.identifier,))

        after = self.overview("this-month")
        for key in ("activeVolunteers", "totalDonors", "attendeesRegistered"):
            with self.subTest(key=key):
                self.assertEqual(after[key], before[key] + 1)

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

        self.assertEqual(self.overview("this-month")["itemsDistributed"], 3)

    def test_donations_follow_period(self):
        self.cursor.execute("""
            INSERT INTO donors (fullname, preferred_contact)
            VALUES (%s, 'email')
        """, (self.identifier,))
        donor_id = self.cursor.lastrowid

        for day, amount in (("2990-06-30", "10.25"), ("2990-07-01", "5.50")):
            self.cursor.execute("""
                INSERT INTO donations (donor_id, donation_date, amount)
                VALUES (%s, %s, %s)
            """, (donor_id, day, amount))

        self.assertEqual(
            self.overview("this-month")["moneyDonated"], Decimal("10.25")
        )
        self.assertEqual(
            self.overview("this-year")["moneyDonated"], Decimal("15.75")
        )


if __name__ == "__main__":
    unittest.main()
