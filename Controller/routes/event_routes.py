
from flask import Blueprint, render_template, request, abort, redirect, url_for
from datetime import date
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


# Create a new event
@event_bp.post("/")
def create():
    # Accept both a normal HTML form and JSON
    data = request.get_json(silent=True) or request.form

    type_id = data.get("type_id")
    location = (data.get("location") or "").strip()
    event_date = data.get("event_date")

    if not type_id or not location or not event_date:
        error = "Please fill in the event type, location, and date."
        if request.is_json:
            return {"error": error}, 400
        return render_template(
            "event_form.html",
            eventTypes=Event.get_types(),
            error=error,
            form=data
        ), 400

    try:
        event = Event(
            type_id=int(type_id),
            location=location,
            event_date=date.fromisoformat(event_date)
        )
        event.save()
    except ValueError:
        error = "The event type or date is not valid."
        if request.is_json:
            return {"error": error}, 400
        return render_template(
            "event_form.html",
            eventTypes=Event.get_types(),
            error=error,
            form=data
        ), 400

    if request.is_json:
        return {"message": "Event created", "id": event.id}, 201
    return redirect(url_for("events.detail", event_id=event.id))