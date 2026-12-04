from datetime import date

from mysql.connector.errors import IntegrityError
from flask import Blueprint, render_template, request, abort, redirect, url_for, g
from Model.attendee_model import Attendee, CONTACT_METHODS, ENTRY_TYPES, GENDERS
from Logic.authorization import require_admin
from Logic.logic_utils import AuthenticationError, AuthorizationError

attendee_bp = Blueprint("attendees", __name__)


@attendee_bp.before_request
def authorize_attendee_request():
    """Protect internal attendee routes during the admin demonstration."""
    identity = g.get("identity")
    if identity is None:
        abort(401)

    permissions = {
        "attendees.index": "attendees.view_all",
        "attendees.detail": "attendees.view_all",
        "attendees.new": "attendees.create",
        "attendees.create": "attendees.create",
        "attendees.edit": "attendees.edit",
        "attendees.update": "attendees.edit",
    }
    # Permanent deletion and unrecognized endpoints are denied by default.
    permission_name = permissions.get(request.endpoint)
    if permission_name is None:
        abort(403)

    try:
        require_admin(identity.user_id, identity.session_version, permission_name)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)


def page(template, **context):
    """Render an attendees template with the authenticated header context."""
    return render_template(
        template,
        activeTab="attendees",
        entryTypes=Attendee.get_entry_types(),
        genders=GENDERS,
        contactMethods=CONTACT_METHODS,
        **context
    )


def wants_html():
    """True when a browser asks for the page; False for JavaScript/API calls (JSON)."""
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "text/html"


def form_values(attendee):
    """Turn a stored attendee row into the values the form fields expect."""
    first_shared = attendee.get("firstSharedAt")
    return {
        "identifier": attendee.get("personalIdentifier") or "",
        "name": attendee.get("name") or "",
        "age": attendee.get("age") or "",
        "gender": attendee.get("gender") or "",
        "volunteerInterest": "yes" if attendee.get("volunteerInterest") else "no",
        "email": attendee.get("email") or "",
        "phone": attendee.get("phone") or "",
        "preferredContact": attendee.get("preferredContact") or "phone",
        "eventDate": first_shared.isoformat() if first_shared else "",
        "source": attendee.get("entryType") or "Staff Entry",
    }


def attendee_from_form(form, attendee_id=None):
    """Build an Attendee from the submitted form. Raises ValueError with a friendly message."""
    identifier = form.get("identifier", "").strip()
    name = form.get("name", "").strip() or None
    email = form.get("email", "").strip() or None
    phone = form.get("phone", "").strip() or None
    gender = form.get("gender", "").strip() or None
    preferred_contact = form.get("preferredContact", "phone")
    entry_type = form.get("source", "Staff Entry")
    volunteer_interest = form.get("volunteerInterest") == "yes"

    if not identifier:
        raise ValueError("Please enter an identifier, such as Neighbor #0000.")

    age_text = form.get("age", "").strip()
    age = None
    if age_text:
        try:
            age = int(age_text)
        except ValueError:
            raise ValueError("Age must be a whole number.")
        if age <= 0:
            raise ValueError("Age must be greater than zero.")

    if gender is not None and gender not in GENDERS:
        raise ValueError("Please choose a gender from the list.")
    if preferred_contact not in CONTACT_METHODS:
        raise ValueError("Please choose email or phone as the preferred contact.")
    if preferred_contact == "email" and not email and phone:
        raise ValueError("Email is the preferred contact, so please enter an email.")
    if preferred_contact == "phone" and not phone and email:
        raise ValueError("Phone is the preferred contact, so please enter a phone number.")
    if entry_type not in ENTRY_TYPES:
        raise ValueError("Please choose a valid entry source.")

    try:
        first_shared_at = date.fromisoformat(form.get("eventDate", ""))
    except ValueError:
        raise ValueError("Please enter the date the neighbor first shared information.")

    return Attendee(
        id=attendee_id,
        personal_identifier=identifier,
        name=name,
        email=email,
        phone=phone,
        preferred_contact=preferred_contact,
        age=age,
        gender=gender,
        entry_type=entry_type,
        volunteer_interest=volunteer_interest,
        first_shared_at=first_shared_at,
    )


# Display all attendees
@attendee_bp.get("/")
def index():
    selected_entry_type = request.args.get("entry_type") or None
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "newest")

    attendees = Attendee.get_all(
        entry_type=selected_entry_type,
        search=search,
        sort=sort
    )

    if not wants_html():
        return {"attendees": attendees}

    return page(
        "attendee_page.html",
        attendees=attendees,
        stats=Attendee.get_stats(),
        filters={
            "entry_type": selected_entry_type,
            "q": search,
            "sort": sort
        },
        message=request.args.get("message")
    )


# Display the form for registering an attendee
@attendee_bp.get("/new")
def new():
    return page(
        "attendee_form.html",
        mode="new",
        error=None,
        form={
            "volunteerInterest": "no",
            "preferredContact": "phone",
            "eventDate": date.today().isoformat(),
            "source": "Staff Entry",
        }
    )


# View a specific attendee (JSON); browsers go to the edit form
@attendee_bp.get("/<int:attendee_id>")
def detail(attendee_id):
    attendee = Attendee.get_by_id(attendee_id)

    if attendee is None:
        abort(404)

    if wants_html():
        return redirect(url_for("attendees.edit", attendee_id=attendee_id))

    if attendee.get("firstSharedAt"):
        attendee["firstSharedAt"] = attendee["firstSharedAt"].isoformat()
    return attendee


# Register a new attendee (HTML form)
@attendee_bp.post("/")
def create():
    try:
        attendee = attendee_from_form(request.form)
        attendee.save()
    except ValueError as err:
        return page(
            "attendee_form.html",
            mode="new",
            error=str(err),
            form=request.form
        ), 400

    return redirect(url_for(
        "attendees.index",
        message=f"{attendee.personal_identifier} was registered."
    ))


# Display the form for editing an attendee
@attendee_bp.get("/<int:attendee_id>/edit")
def edit(attendee_id):
    attendee = Attendee.get_by_id(attendee_id)

    if attendee is None:
        abort(404)

    return page(
        "attendee_form.html",
        mode="edit",
        attendeeId=attendee_id,
        error=None,
        form=form_values(attendee)
    )


# Save changes to an attendee (HTML form)
@attendee_bp.post("/<int:attendee_id>/edit")
def update(attendee_id):
    if Attendee.get_by_id(attendee_id) is None:
        abort(404)

    try:
        attendee = attendee_from_form(request.form, attendee_id=attendee_id)
        attendee.update()
    except ValueError as err:
        return page(
            "attendee_form.html",
            mode="edit",
            attendeeId=attendee_id,
            error=str(err),
            form=request.form
        ), 400

    return redirect(url_for(
        "attendees.index",
        message=f"{attendee.personal_identifier} was updated."
    ))


# Remove an attendee (HTML form; blocked by authorization hook for now)
@attendee_bp.post("/<int:attendee_id>/delete")
def delete(attendee_id):
    attendee = Attendee.get_by_id(attendee_id)

    if attendee is None:
        abort(404)

    try:
        Attendee.delete(attendee_id)
    except IntegrityError:
        return redirect(url_for(
            "attendees.index",
            message=f"{attendee['personalIdentifier']} has linked records and can't be removed."
        ))

    return redirect(url_for(
        "attendees.index",
        message=f"{attendee['personalIdentifier']} was removed."
    ))
