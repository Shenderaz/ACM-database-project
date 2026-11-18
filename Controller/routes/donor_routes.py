from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, render_template, request, abort, redirect, url_for
from Model.donor_model import Donor, DONOR_TYPES, DONATION_TYPES
from Controller.routes.event_routes import ORG, TEMP_USER

donor_bp = Blueprint("donors", __name__)


def page(template, **context):
    """Render a donors template with the shared header info."""
    return render_template(
        template,
        org=ORG,
        user=TEMP_USER,
        activeTab="donors",
        donorTypes=DONOR_TYPES,
        donationTypes=DONATION_TYPES,
        **context
    )


# List all donors
@donor_bp.get("/")
def index():
    search = request.args.get("q", "").strip()
    donor_type = request.args.get("type") or None
    sort = request.args.get("sort", "recent")

    return page(
        "donor_page.html",
        donors=Donor.get_all(search=search, donor_type=donor_type, sort=sort),
        stats=Donor.get_stats(),
        filters={"q": search, "type": donor_type, "sort": sort}
    )


# Form to add a new donor
@donor_bp.get("/new")
def new():
    return page("donor_form.html", error=None, form={})


# Create a new donor
@donor_bp.post("/")
def create():
    form = request.form
    name = form.get("name", "").strip()
    donor_type = form.get("donor_type", "individual")
    email = form.get("email", "").strip() or None
    phone = form.get("phone", "").strip() or None

    if not name:
        return page("donor_form.html", error="Please enter the donor's name.", form=form), 400
    if donor_type not in DONOR_TYPES:
        return page("donor_form.html", error="Please choose a valid donor type.", form=form), 400

    donor = Donor(name=name, donor_type=donor_type, email=email, phone=phone)
    donor.save()
    return redirect(url_for("donors.detail", donor_id=donor.id))


# View one donor and their donations
@donor_bp.get("/<int:donor_id>")
def detail(donor_id):
    donor = Donor.get_by_id(donor_id)
    if donor is None:
        abort(404)

    donations = Donor.get_donations(donor_id)
    total = sum((d["amount"] for d in donations), Decimal("0"))

    return page(
        "donor_detail.html",
        donor=donor,
        donations=donations,
        total=total,
        error=request.args.get("error"),
        today=date.today().isoformat()
    )


# Record a donation for a donor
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
