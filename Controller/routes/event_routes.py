from flask import Blueprint, render_template, request, abort
from Model.event_model import Event

event_bp = Blueprint("events", __name__)


@event_bp.get("/")
def index():
    selected_type = request.args.get("type")
    selected_status = request.args.get("status")
    search = request.args.get("q", "")
    sort = request.args.get("sort", "newest")

    events = Event.get_all(
        type_id=selected_type,
        status=selected_status,
        search=search,
        sort=sort
    )

    event_types = Event.get_types()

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
        "totalEvents": len(Event.get_all()),
        "activeVolunteers": 0,
        "totalDonors": 0,
        "attendeesRegistered": 0,
        "volunteerHours": 0,
        "fundsRaised": 0
    }

    statuses = [
    {"id": "upcoming", "name": "Upcoming"},
    {"id": "active", "name": "Active"},
    {"id": "completed", "name": "Completed"},
    {"id": "cancelled", "name": "Cancelled"}
    ]

    return render_template(
        "event_page.html",
        org=org,
        user=user,
        stats=stats,
        events=events,
        eventTypes=event_types,
        statuses=statuses,
        filters={
            "type": selected_type,
            "status": selected_status,
            "q": search,
            "sort": sort
        },
        activeTab="events"
    )


# View a specific event
@event_bp.get("/<int:event_id>")
def detail(event_id):
    event = Event.get_by_id(event_id)

    if event is None:
        abort(404)

    return render_template(
        "event_detail.html",
        event=event
    )


# Display the form for creating an event
@event_bp.get("/new")
def new():
    event_types = Event.get_types()

    return render_template(
        "event_form.html",
        eventTypes=event_types
    )

@event_bp.get("/history")
def history():
    events = Event.get_all(sort="newest")

    past_events = [
        event for event in events
        if event["status"] in ("completed", "cancelled")
    ]

    return render_template(
        "event_history.html",
        events=past_events
    )

# Create a new event
@event_bp.post("/")
def create():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return {"error": "Invalid JSON"}, 400

    return {"message": "Not implemented yet"}, 501
