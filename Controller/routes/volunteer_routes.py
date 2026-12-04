from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    abort,
    g
)

from Model.volunteer_model import Volunteer

from Logic.authorization import require_admin
from Logic.logic_utils import AuthenticationError, AuthorizationError


volunteer_bp = Blueprint("volunteers", __name__)

EVENT_PREFERENCES = [
    "Free Market",
    "Gardening",
    "Food Sharing",
    "Friends Giving",
    "Winter Solstice",
    "Community Event",
]

VALID_STATUSES = {"active", "inactive", "pending"}


# ============================================================
# VOLUNTEER AUTHORIZATION
# ============================================================

@volunteer_bp.before_request
def authorize_volunteer_request():
    """Protect volunteer records and operations."""

    identity = g.get("identity")

    if identity is None:
        abort(401)

    permissions = {
        "volunteers.index": "volunteers.view_all",
        "volunteers.create": "volunteers.create",
        "volunteers.update": "volunteers.edit",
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


def get_form_data():
    """Read the fields used by Volunteer_Page.html."""

    fullname = (
        request.form.get("fullname")
        or request.form.get("name", "")
    ).strip()

    preferred_contact = request.form.get(
        "preferred_contact", "email"
    ).strip().lower()

    status = request.form.get(
        "status", "Pending"
    ).strip().lower()

    if not fullname:
        abort(400, "Full name is required.")

    if preferred_contact not in {"email", "phone"}:
        abort(400, "Invalid preferred contact.")

    if status not in VALID_STATUSES:
        abort(400, "Invalid volunteer status.")

    preferences = request.form.getlist("preferences")

    if any(p not in EVENT_PREFERENCES for p in preferences):
        abort(400, "Invalid event preference.")

    try:
        age = (
            int(request.form["age"])
            if request.form.get("age") else None
        )

        hours = int(request.form.get("total_hours") or 0)
        past_events = int(request.form.get("past_events") or 0)

    except ValueError:
        abort(400, "Age, hours, and past events must be numbers.")

    if (age is not None and age < 1) or hours < 0 or past_events < 0:
        abort(400, "Numeric values must be nonnegative.")

    return {
        "fullname": fullname,
        "preferred_contact": preferred_contact,
        "email": request.form.get("email", "").strip() or None,
        "phone": request.form.get("phone", "").strip() or None,
        "age": age,
        "gender": request.form.get("gender", "").strip() or None,
        "event_preferences": ", ".join(preferences),
        "hours_contributed": hours,
        "events_participated": past_events,
        "status": status,
    }


# Display Volunteers page
@volunteer_bp.get("/")
def index():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()

    if status.lower() == "all":
        status = ""

    volunteers = Volunteer.get_all(
        status=status,
        search=search
    )

    # Dashboard totals, independent of search filters
    all_volunteers = Volunteer.get_all()

    active_count = sum(
        1 for v in all_volunteers
        if (v.status or "").lower() == "active"
    )

    total_hours = sum(
        v.hours_contributed or 0
        for v in all_volunteers
    )

    return render_template(
        "Volunteer_Page.html",
        activeTab="volunteers",
        volunteers=volunteers,
        active_count=active_count,
        total_hours=total_hours,
        search=search,
        selected_status=status,
        event_preferences=EVENT_PREFERENCES,
    )


# Add Volunteer
@volunteer_bp.post("/add")
def create():
    data = get_form_data()

    volunteer = Volunteer(**data)
    volunteer.save()

    return redirect(url_for("volunteers.index"))


# Edit Volunteer
@volunteer_bp.post("/<int:volunteer_id>/edit")
def update(volunteer_id):
    volunteer = Volunteer.get_by_id(volunteer_id)

    if volunteer is None:
        abort(404)

    data = get_form_data()

    for field, value in data.items():
        setattr(volunteer, field, value)

    volunteer.save()

    return redirect(url_for("volunteers.index"))


# Remove Volunteer
@volunteer_bp.post("/<int:volunteer_id>/delete")
def delete(volunteer_id):
    volunteer = Volunteer.get_by_id(volunteer_id)

    if volunteer is None:
        abort(404)

    confirmation = request.form.get(
        "confirm_name", ""
    ).strip()

    if confirmation != volunteer.fullname:
        abort(400, "Volunteer name confirmation does not match.")

    Volunteer.delete(volunteer_id)

    return redirect(url_for("volunteers.index"))
