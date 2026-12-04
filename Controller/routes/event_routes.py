from flask import Blueprint, render_template, request, abort, redirect, url_for, g
from datetime import date
from decimal import Decimal, InvalidOperation
from Model.event_model import Event
from Logic.logic_utils import (logic_transaction, AuthenticationError, AuthorizationError)
from Logic.authorization import require_admin as authorize_admin

event_bp = Blueprint("events", __name__)

# Shared header info for every events page
ORG = {
    "shortName": "ACM",
    "name": "ACM"
}

STATUSES = [
    {"id": "upcoming", "name": "Upcoming"},
    {"id": "active", "name": "Active"},
    {"id": "completed", "name": "Completed"},
    {"id": "cancelled", "name": "Cancelled"}
]

# Whole-number fields an admin can edit, with their form labels
INT_FIELDS = {
    "volunteers": "Volunteers",
    "volunteers_needed": "Volunteers needed",
    "volunteer_hours": "Volunteer hours",
    "total_donation_count": "Total donations",
}

# Dollar amount fields an admin can edit, with their form labels
MONEY_FIELDS = {
    "event_budget": "Event budget",
    "money_donated": "Money donated",
    "current_budget": "Current budget",
    "current_costs": "Current costs",
}

# Free-text fields an admin can edit
TEXT_FIELDS = ("impact", "dietary_restrictions", "food_preferences")


def require_admin(permission_name="events.edit"):
    """Require an authenticated administrator with the effective permission."""
    identity = g.get("identity")
    if identity is None:
        abort(401)
    try:
        return authorize_admin(identity.user_id, identity.session_version, permission_name)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)


@event_bp.before_request
def authorize_event_request():
    """Protect internal event routes during the administrator demonstration."""
    permissions = {
        "events.index": "events.view_internal",
        "events.detail": "events.view_internal",
        "events.history": "events.view_internal",
        "events.new": "events.create",
        "events.create": "events.create",
        "events.edit": "events.edit",
        "events.update": "events.edit"
    }
    permission_name = permissions.get(request.endpoint)
    if permission_name is None:
        abort(403)
    require_admin(permission_name)


def form_values(event):
    """Turn a stored event row into the values the edit form fields expect."""
    return {
        "type_id": event["type_id"],
        "location": event["location"],
        "event_date": event["date"].isoformat(),
        "status": event["status"],
        "attendance": "" if event["attendance"] is None else event["attendance"],
        "volunteers": event["volunteers"],
        "volunteers_needed": event["volunteersNeeded"],
        "volunteer_hours": event["volunteerHours"],
        "total_donation_count": event["totalDonationCount"],
        "event_budget": event["eventBudget"],
        "money_donated": event["moneyDonated"],
        "current_budget": event["currentBudget"],
        "current_costs": event["currentCosts"],
        "impact": event["impact"] or "",
        "dietary_restrictions": event["dietaryRestrictions"] or "",
        "food_preferences": event["foodPreferences"] or "",
    }


def event_from_form(form, event_id):
    """Build an Event from the submitted edit form. Raises ValueError with a friendly message."""
    type_id = form.get("type_id", "")
    location = form.get("location", "").strip()
    event_date = form.get("event_date", "")
    status = form.get("status", "")

    if not type_id or not location or not event_date:
        raise ValueError("Please fill in the event type, location, and date.")
    if len(location) > 120:
        raise ValueError("Location must be 120 characters or fewer.")
    if status not in [s["id"] for s in STATUSES]:
        raise ValueError("Please choose a status from the list.")

    try:
        type_id = int(type_id)
    except ValueError:
        raise ValueError("Please choose an event type from the list.")

    try:
        event_date = date.fromisoformat(event_date)
    except ValueError:
        raise ValueError("Please enter a valid event date.")

    def whole_number(name, label):
        text = str(form.get(name, "")).strip() or "0"
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{label} must be a whole number.")
        if value < 0:
            raise ValueError(f"{label} can't be negative.")
        return value

    def money(name, label):
        text = str(form.get(name, "")).strip().replace("$", "").replace(",", "") or "0"
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"{label} must be a dollar amount.")
        if not value.is_finite() or value < 0:
            raise ValueError(f"{label} must be zero or more.")
        if value != value.quantize(Decimal("0.01")):
            raise ValueError(f"{label} can have at most two decimal places.")
        return value.quantize(Decimal("0.01"))

    attendance_text = str(form.get("attendance", "")).strip()
    attendance = whole_number("attendance", "Attendance") if attendance_text else None

    fields = {name: whole_number(name, label) for name, label in INT_FIELDS.items()}
    fields.update({name: money(name, label) for name, label in MONEY_FIELDS.items()})
    fields.update({name: form.get(name, "").strip() or None for name in TEXT_FIELDS})

    return Event(
        id=event_id,
        type_id=type_id,
        location=location,
        event_date=event_date,
        status=status,
        attendance=attendance,
        **fields
    )


def page(template, **context):
    """Render an events template with the shared header info."""
    return render_template(
        template,
        activeTab="events",
        **context
    )


def event_list_context():
    """Events, stats and filter values for an events list page.

    Shared by the staff events page and the public guest events page.
    """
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

    return {
        "stats": stats,
        "events": events,
        "eventTypes": Event.get_types(),
        "statuses": STATUSES,
        "maxEvents": len(events),
        "filters": {
            "type": selected_type,
            "status": selected_status,
            "q": search,
            "sort": sort
        }
    }


# List all events
@event_bp.get("/")
def index():
    return page("event_page.html", **event_list_context())


# Display the form for creating an event
@event_bp.get("/new")
def new():
    return page(
        "event_form.html",
        mode="new",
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

    return page(
        "event_detail.html",
        event=event,
        message=request.args.get("message")
    )


# Display the form for editing an event (admins only)
@event_bp.get("/<int:event_id>/edit")
def edit(event_id):
    event = Event.get_by_id(event_id)

    if event is None:
        abort(404)

    return page(
        "event_form.html",
        mode="edit",
        eventId=event_id,
        eventTypes=Event.get_types(),
        statuses=STATUSES,
        error=None,
        form=form_values(event)
    )


# Save changes to an event (admins only)
@event_bp.post("/<int:event_id>/edit")
def update(event_id):
    if Event.get_by_id(event_id) is None:
        abort(404)

    try:
        event = event_from_form(request.form, event_id)
        # TODO: switch to Logic.event_management.update_event(user_id, session_version, ...)
        # once admin login exists; it adds permission checks and audit logging.
        with logic_transaction() as connection:
            event.update(connection)
    except ValueError as err:
        return page(
            "event_form.html",
            mode="edit",
            eventId=event_id,
            eventTypes=Event.get_types(),
            statuses=STATUSES,
            error=str(err),
            form=request.form
        ), 400

    return redirect(url_for(
        "events.detail",
        event_id=event_id,
        message="Event updated."
    ))

@event_bp.get("/history")
def history():
    events = Event.get_all(sort="newest")

    past_events = [
        event for event in events
        if event["status"] in ("completed", "cancelled")
    ]

    return page(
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
            mode="new",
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