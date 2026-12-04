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


def build_cards(overview):
    """Turn the totals into the cards shown by statistics.html."""
    money = overview["moneyDonated"]

    return [
        {"icon": "EV", "label": "Total Events",
         "value": f"{overview['totalEvents']:,}",
         "description": "Community events organized"},
        {"icon": "AT", "label": "Total Attendance",
         "value": f"{overview['totalAttendance']:,}",
         "description": "Attendance recorded at events"},
        {"icon": "HR", "label": "Volunteer Hours",
         "value": f"{overview['volunteerHours']:,}",
         "description": "Hours recorded at events"},
        {"icon": "DN", "label": "Money Donated",
         "value": "—" if money is None else f"${money:,.2f}",
         "description": "Not available yet" if money is None
                        else "Donations received"},
        {"icon": "IT", "label": "Items Distributed",
         "value": f"{overview['itemsDistributed']:,}",
         "description": "Donated items given out at events"},
        {"icon": "VO", "label": "Active Volunteers",
         "value": f"{overview['activeVolunteers']:,}",
         "description": "Current total, all time"},
        {"icon": "DO", "label": "Total Donors",
         "value": f"{overview['totalDonors']:,}",
         "description": "Current total, all time"},
        {"icon": "RG", "label": "Attendees Registered",
         "value": f"{overview['attendeesRegistered']:,}",
         "description": "Current total, all time"},
    ]


# Display the Statistics page
@statistics_bp.get("/")
def index():
    period = get_period()

    return render_template(
        "statistics.html",
        statistics=build_cards(Statistics.get_overview(period)),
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
