from flask import Blueprint, render_template, request, abort
from Model.attendee_model import Attendee

attendee_bp = Blueprint("attendees", __name__)


# Display all attendees
@attendee_bp.get("/")
def index():
    selected_entry_type = request.args.get("entry_type")
    search = request.args.get("q", "")
    sort = request.args.get("sort", "newest")

    attendees = Attendee.get_all(
        entry_type=selected_entry_type,
        search=search,
        sort=sort
    )

    entry_types = Attendee.get_entry_types()

    org = {
        "shortName": "ACM",
        "name": "ACM"
    }

    # Temporary user information
    user = {
        "initials": "JD",
        "fullName": "Example User",
        "username": "example",
        "role": "User",
        "isAdmin": False
    }

    # Temporary statistics until other models are ready
    stats = {
        "totalEvents": 0,
        "activeVolunteers": 0,
        "totalDonors": 0,
        "attendeesRegistered": len(Attendee.get_all()),
        "volunteerHours": 0,
        "fundsRaised": 0
    }

    return render_template(
        "attendee_page.html",
        org=org,
        user=user,
        stats=stats,
        attendees=attendees,
        entryTypes=entry_types,
        filters={
            "entry_type": selected_entry_type,
            "q": search,
            "sort": sort
        },
        activeTab="attendees"
    )


# View a specific attendee
@attendee_bp.get("/<int:attendee_id>")
def detail(attendee_id):
    attendee = Attendee.get_by_id(attendee_id)

    if attendee is None:
        abort(404)

    return render_template(
        "attendee_detail.html",
        attendee=attendee
    )


# Display the form for creating an attendee
@attendee_bp.get("/new")
def new():
    entry_types = Attendee.get_entry_types()

    return render_template(
        "attendee_form.html",
        entryTypes=entry_types
    )


# Create a new attendee
@attendee_bp.post("/")
def create():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return {"error": "Invalid JSON"}, 400

    return {"message": "Not implemented yet"}, 501
