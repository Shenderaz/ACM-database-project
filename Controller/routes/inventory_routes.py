from flask import Blueprint, render_template, request, abort
from Model.inventory_model import Inventory
from Model.event_inventory_model import EventInventory

inventory_bp = Blueprint("inventory", __name__)


# Display all inventory items
@inventory_bp.get("/")
def index():
    selected_category = request.args.get("category")
    search = request.args.get("q", "")
    sort = request.args.get("sort", "newest")

    items = Inventory.get_all(
        category=selected_category,
        search=search,
        sort=sort
    )

    categories = Inventory.get_categories()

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
    all_items = Inventory.get_all()

    stats = {
        "totalEvents": 0,
        "activeVolunteers": 0,
        "totalDonors": 0,
        "attendeesRegistered": 0,
        "volunteerHours": 0,
        "fundsRaised": 0,
        "totalInventoryItems": len(all_items),
        "totalObjectsDonated": sum(
            item["quantity"] for item in all_items
        )
    }

    return render_template(
        "inventory_page.html",
        org=org,
        user=user,
        stats=stats,
        items=items,
        categories=categories,
        filters={
            "category": selected_category,
            "q": search,
            "sort": sort
        },
        activeTab="inventory"
    )


# View a specific inventory item
@inventory_bp.get("/<int:inventory_id>")
def detail(inventory_id):
    item = Inventory.get_by_id(inventory_id)

    if item is None:
        abort(404)

    return render_template(
        "inventory_detail.html",
        item=item
    )


# Display form for adding an inventory item
@inventory_bp.get("/new")
def new():
    categories = Inventory.get_categories()

    return render_template(
        "inventory_form.html",
        categories=categories
    )


# Create a new inventory item
@inventory_bp.post("/")
def create():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return {"error": "Invalid JSON"}, 400

    return {"message": "Not implemented yet"}, 501


# View inventory assigned to a specific event
@inventory_bp.get("/events/<int:event_id>")
def event_inventory(event_id):
    items = EventInventory.get_by_event(event_id)

    return render_template(
        "event_inventory.html",
        eventId=event_id,
        items=items
    )


# Retrieve available inventory
@inventory_bp.get("/available")
def available():
    items = EventInventory.get_available_inventory()

    return {
        "items": items
    }, 200


# Allocate inventory to an event
@inventory_bp.post("/allocate")
def allocate():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return {"error": "Invalid JSON"}, 400

    return {"message": "Not implemented yet"}, 501
