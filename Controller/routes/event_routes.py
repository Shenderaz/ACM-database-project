from flask import Blueprint, render_template, request, abort, redirect, url_for
from datetime import date
from Model.event_model import Event

event_bp = Blueprint("events", __name__)

# Shared header info for every events page
ORG = {
    "shortName": "ACM",
    "name": "ACM"
}

# Temporary user information until login is finished
TEMP_USER = {
    "initials": "JD",
    "fullName": "Example User",
    "username": "example",
    "role": "User",
    "isAdmin": False
}


def page(template, **context):
    """Render an events template with the shared header info."""
    return render_template(
        template,
        org=ORG,
        user=TEMP_USER,
        activeTab="events",
        **context
    )


# List all events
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

    return page(
        "event_page.html",
        stats=stats,
        events=events,
        eventTypes=Event.get_types(),
        statuses=statuses,
        maxEvents=len(events),
        filters={
            "type": selected_type,
            "status": selected_status,
            "q": search,
            "sort": sort
        }
    )


# Display the form for creating an event
@event_bp.get("/new")
def new():
    return page(
        "event_form.html",
        eventTypes=Event.get_types(),
        error=None,
        form={}
    )


# View a specific event
@event_bp.get("/<int:event_id>")
def detail(event_id):
    event = Event.get_by_id(event_id)

    if event is None:
        abort(404)

    return page("event_detail.html", event=event)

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
    # Accept both a normal HTML form and JSON
    data = request.get_json(silent=True) or request.form

    type_id = data.get("type_id")
    location = (data.get("location") or "").strip()
    event_date = data.get("event_date")

    def form_error(message):
        if request.is_json:
            return {"error": message}, 400
        return page(
            "event_form.html",
            eventTypes=Event.get_types(),
            error=message,
            form=data
        ), 400

    if not type_id or not location or not event_date:
        return form_error("Please fill in the event type, location, and date.")

    try:
        event = Event(
            type_id=int(type_id),
            location=location,
            event_date=date.fromisoformat(event_date)
        )
        event.save()
    except ValueError:
        return form_error("The event type or date is not valid.")

    if request.is_json:
        return {"message": "Event created", "id": event.id}, 201
    return redirect(url_for("events.detail", event_id=event.id))