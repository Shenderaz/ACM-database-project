from datetime import date
from decimal import Decimal

from flask import (
    Blueprint,
    render_template,
    request,
    abort,
    g
)

from Model.statistics_model import Statistics

from Logic.authorization import require_admin
from Logic.logic_utils import AuthenticationError, AuthorizationError

statistics_bp = Blueprint("statistics", __name__)

# ============================================================
# STATISTICS AUTHORIZATION
# ============================================================

@statistics_bp.before_request
def authorize_statistics_request():
    """Protect internal statistics and reporting data."""

    identity = g.get("identity")

    if identity is None:
        abort(401)

    permissions = {
        "statistics.index": "statistics.view_internal",
        "statistics.data": "statistics.view_internal",
    }

    permission_name = permissions.get(request.endpoint)

    if permission_name is None:
        abort(403)

    try:
        require_admin(
            identity.user_id,
            identity.session_version,
            permission_name
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

# How often the page asks for fresh numbers, in seconds
REFRESH_SECONDS = 30

# Tabs above the charts: one section is shown at a time, or all of them
VIEWS = [
    {"id": "events", "name": "Events & Attendance", "icon": "bi-calendar-event"},
    {"id": "giving", "name": "Giving", "icon": "bi-heart"},
    {"id": "volunteers", "name": "Volunteers", "icon": "bi-people"},
    {"id": "items", "name": "Items", "icon": "bi-box-seam"},
    {"id": "table", "name": "Month by Month", "icon": "bi-table"},
    {"id": "all", "name": "All", "icon": "bi-grid"},
]
DEFAULT_VIEW = "events"


def get_view():
    """Read the selected tab; an unknown value falls back to the default."""
    view = request.args.get("view")
    return view if view in {v["id"] for v in VIEWS} else DEFAULT_VIEW


def get_year():
    """Read the year to report on, rejecting years with no possible data."""
    years = Statistics.get_years()
    raw = request.args.get("year")

    if raw is None or raw == "":
        return date.today().year, years

    try:
        year = int(raw)
    except ValueError:
        abort(400, "Invalid year.")

    if year not in years:
        abort(400, "Invalid year.")

    return year, years


def format_money(value):
    return f"${value:,.2f}"


def build_groups(stats):
    """Group the year's totals into the panels shown by statistics.html.

    Each metric has a key ("section.field") so the page can update its
    value in place when it refreshes. "Current total" metrics are counts
    of records today and do not change with the year.
    """
    totals = stats["totals"]
    current = stats["current"]

    def metric(label, section, field, description, money=False):
        value = stats[section][field]
        return {
            "label": label,
            "key": f"{section}.{field}",
            "money": money,
            "value": format_money(value) if money else f"{value:,}",
            "description": description,
        }

    return [
        {
            "title": "Events & Attendance",
            "icon": "bi-calendar-event-fill",
            "accent": "accent-purple",
            "metrics": [
                metric("Events held", "totals", "events",
                       "Events this year, not counting cancelled ones"),
                metric("Total attendance", "totals", "attendance",
                       "Attendance recorded at those events"),
                metric("Attendees registered", "current",
                       "attendeesRegistered", "Current total"),
            ],
        },
        {
            "title": "Volunteers",
            "icon": "bi-people-fill",
            "accent": "accent-green",
            "metrics": [
                metric("Volunteers at events", "totals", "volunteers",
                       "Volunteer spots filled at events"),
                metric("Volunteer hours", "totals", "volunteerHours",
                       "Hours recorded at events"),
                metric("Active volunteers", "current", "activeVolunteers",
                       "Current total"),
            ],
        },
        {
            "title": "Giving",
            "icon": "bi-heart-fill",
            "accent": "accent-gold",
            "metrics": [
                metric("Donations received", "totals", "moneyDonated",
                       "Value of all gifts this year", money=True),
                metric("Donors who gave", "totals", "donors",
                       "Each donor counted once"),
                metric("Items distributed", "totals", "itemsDistributed",
                       "Donated items given out at events"),
            ],
        },
    ]


def to_json(stats):
    """Statistics as JSON-safe values; money is sent as a 2-decimal string."""
    def clean(values):
        return {
            k: f"{v:.2f}" if isinstance(v, Decimal) else v
            for k, v in values.items()
        }

    # Lists, not objects: Flask sorts JSON keys, which would lose the order
    def series(by_name):
        return [{"name": name, "data": data} for name, data in by_name.items()]

    return {
        **stats,
        "months": [clean(m) for m in stats["months"]],
        "totals": clean(stats["totals"]),
        "eventsByType": series(stats["eventsByType"]),
        "giftsByType": series(stats["giftsByType"]),
    }


# Display the Statistics page
@statistics_bp.get("/")
def index():
    year, years = get_year()
    stats = Statistics.get_year(year)

    return render_template(
        "statistics.html",
        groups=build_groups(stats),
        stats=to_json(stats),
        years=years,
        selectedYear=year,
        views=VIEWS,
        selectedView=get_view(),
        refreshSeconds=REFRESH_SECONDS,
        activeTab="statistics"
    )


# Monthly totals and chart data as JSON, polled by the page
@statistics_bp.get("/data")
def data():
    year, _ = get_year()
    return to_json(Statistics.get_year(year))
