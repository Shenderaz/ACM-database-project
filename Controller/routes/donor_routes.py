from datetime import date
from decimal import Decimal, InvalidOperation

from flask import (
    Blueprint,
    render_template,
    request,
    abort,
    redirect,
    url_for,
    g
)
from Model.donor_model import (
    Donor, TABLE_FIELDS, DONOR_STATUSES, CONTACT_METHODS, DONATION_TYPES
)
from Logic.authorization import require_admin
from Logic.logic_utils import AuthenticationError, AuthorizationError

donor_bp = Blueprint("donors", __name__)

# ============================================================
# DONOR AUTHORIZATION
# ============================================================

@donor_bp.before_request
def authorize_donor_request():
    """Protect donor records and operations."""

    identity = g.get("identity")

    if identity is None:
        abort(401)

    permissions = {
        "donors.index": "donors.view_all",
        "donors.detail": "donors.view_all",
        "donors.new": "donors.create",
        "donors.create": "donors.create",
        "donors.update": "donors.edit",
        "donors.add_donation": "donors.edit",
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

def api_fields(data):
    """Keep only donor columns from JSON. Accepts "name" or "fullname" for the name."""
    fields = {k: v for k, v in data.items() if k in TABLE_FIELDS or k == "name"}
    if "fullname" in fields:
        fields["name"] = fields.pop("fullname")
    return fields


def wants_html():
    """True when a browser asks for the page; False for JavaScript/API calls (JSON)."""
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "text/html"


def page(template, **context):
    """Render a donors template with authenticated account information."""

    return render_template(
        template,
        activeTab="donors",
        donorStatuses=DONOR_STATUSES,
        contactMethods=CONTACT_METHODS,
        donationTypes=DONATION_TYPES,
        **context
    )


# List donors (web page for browsers, JSON for the API)
@donor_bp.get("/")
def index():
    search = request.args.get("q", "").strip()
    status = request.args.get("status") or None

    if not wants_html():
        donors = Donor.get_all(status=status, search=search)
        return [d.to_dict() for d in donors]

    sort = request.args.get("sort", "recent")
    return page(
        "donor_page.html",
        donors=Donor.get_page_rows(search=search, status=status, sort=sort),
        stats=Donor.get_stats(),
        filters={"q": search, "status": status, "sort": sort}
    )


# Form to add a new donor
@donor_bp.get("/new")
def new():
    return page("donor_form.html", error=None, form={})


# View one donor (web page for browsers, JSON for the API)
@donor_bp.get("/<int:donor_id>")
def detail(donor_id):
    donor = Donor.get_by_id(donor_id)
    if donor is None:
        abort(404)

    if not wants_html():
        return donor.to_dict()

    donations = Donor.get_donations(donor_id)
    return page(
        "donor_detail.html",
        donor=donor,
        donations=donations,
        error=request.args.get("error"),
        today=date.today().isoformat()
    )


# Create a donor (JSON from the API, or the HTML form)
@donor_bp.post("/")
def create():
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return {"error": "name and preferred_contact are required"}, 400
        fields = api_fields(data)
        if not fields.get("name") or not fields.get("preferred_contact"):
            return {"error": "name and preferred_contact are required"}, 400

        donor = Donor(**fields)
        try:
            donor.save()
        except ValueError as err:
            return {"error": str(err)}, 400
        return donor.to_dict(), 201

    form = request.form
    name = form.get("name", "").strip()
    preferred_contact = form.get("preferred_contact", "email")
    email = form.get("email", "").strip() or None
    phone = form.get("phone", "").strip() or None

    def form_error(message):
        return page("donor_form.html", error=message, form=form), 400

    if not name:
        return form_error("Please enter the donor's name.")
    if preferred_contact not in CONTACT_METHODS:
        return form_error("Please choose email or phone as the preferred contact.")
    if preferred_contact == "email" and not email:
        return form_error("Please enter an email, since email is the preferred contact.")
    if preferred_contact == "phone" and not phone:
        return form_error("Please enter a phone number, since phone is the preferred contact.")

    donor = Donor(name=name, preferred_contact=preferred_contact, email=email, phone=phone)
    donor.save()
    return redirect(url_for("donors.detail", donor_id=donor.id))


# Update a donor (API)
@donor_bp.put("/<int:donor_id>")
def update(donor_id):
    donor = Donor.get_by_id(donor_id)
    if donor is None:
        abort(404)

    data = request.get_json(silent=True) or {}
    for k, v in api_fields(data).items():
        setattr(donor, k, v)

    try:
        donor.save()
    except ValueError as err:
        return {"error": str(err)}, 400
    return donor.to_dict()


# Delete a donor (API)
@donor_bp.delete("/<int:donor_id>")
def delete(donor_id):
    if not Donor.delete(donor_id):
        abort(404)
    return {"message": "deleted"}


# Record a donation for a donor (HTML form)
@donor_bp.post("/<int:donor_id>/donations")
def add_donation(donor_id):
    if Donor.get_by_id(donor_id) is None:
        abort(404)

    form = request.form
    donation_type = form.get("donation_type", "money")
    description = form.get("description", "").strip() or None

    def fail(message):
        return redirect(url_for("donors.detail", donor_id=donor_id, error=message))

    try:
        donation_date = date.fromisoformat(form.get("donation_date", ""))
    except ValueError:
        return fail("Please enter a valid date.")

    try:
        amount = Decimal(form.get("amount", "0") or "0")
    except InvalidOperation:
        return fail("The amount must be a number.")

    if amount < 0:
        return fail("The amount cannot be negative.")
    if donation_type not in DONATION_TYPES:
        return fail("Please choose a valid donation type.")

    Donor.add_donation(donor_id, donation_date, donation_type, amount, description)
    return redirect(url_for("donors.detail", donor_id=donor_id))
