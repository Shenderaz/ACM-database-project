from flask import (
    Blueprint,
    render_template,
    request,
    abort,
    g
)

from Model.statistics_model import Statistics, PERIODS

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

def get_period():
    """Read the reporting period, rejecting unknown values."""
    period = request.args.get("period") or "all-time"

    if period not in {p["id"] for p in PERIODS}:
        abort(400, "Invalid reporting period.")

    return period


def build_groups(overview):
    """Group the totals into the panels shown by statistics.html.

    Each group has a title, a Bootstrap icon, an accent colour class and
    its metrics (label, value, short explanation). "Current total" metrics
    are counts of records today and do not change with the period.
    """
    money = overview["moneyDonated"]

    return [
        {
            "title": "Events & Attendance",
            "icon": "bi-calendar-event-fill",
            "accent": "accent-purple",
            "metrics": [
                {"label": "Events held",
                 "value": f"{overview['totalEvents']:,}",
                 "description": "Community events in this period"},
                {"label": "Total attendance",
                 "value": f"{overview['totalAttendance']:,}",
                 "description": "Attendance recorded at those events"},
                {"label": "Attendees registered",
                 "value": f"{overview['attendeesRegistered']:,}",
                 "description": "Current total"},
            ],
        },
        {
            "title": "Volunteers",
            "icon": "bi-people-fill",
            "accent": "accent-green",
            "metrics": [
                {"label": "Volunteer hours",
                 "value": f"{overview['volunteerHours']:,}",
                 "description": "Hours recorded at events"},
                {"label": "Active volunteers",
                 "value": f"{overview['activeVolunteers']:,}",
                 "description": "Current total"},
            ],
        },
        {
            "title": "Giving",
            "icon": "bi-heart-fill",
            "accent": "accent-gold",
            "metrics": [
                {"label": "Money donated",
                 "value": "—" if money is None else f"${money:,.2f}",
                 "description": "Not available yet" if money is None
                                else "Donations received"},
                {"label": "Items distributed",
                 "value": f"{overview['itemsDistributed']:,}",
                 "description": "Donated items given out at events"},
                {"label": "Donors",
                 "value": f"{overview['totalDonors']:,}",
                 "description": "Current total"},
            ],
        },
    ]


# Display the Statistics page
@statistics_bp.get("/")
def index():
    period = get_period()

    return render_template(
        "statistics.html",
        groups=build_groups(Statistics.get_overview(period)),
        periods=PERIODS,
        selectedPeriod=period,
        activeTab="statistics"
    )


# Totals and chart data as JSON
@statistics_bp.get("/data")
def data():
    period = get_period()
    overview = Statistics.get_overview(period)

    if overview["moneyDonated"] is not None:
        overview["moneyDonated"] = str(overview["moneyDonated"])

    attendance = Statistics.get_attendance_by_event(period)
    for event in attendance:
        event["date"] = event["date"].isoformat()

    return {
        "period": period,
        "overview": overview,
        "attendanceByEvent": attendance
    }
