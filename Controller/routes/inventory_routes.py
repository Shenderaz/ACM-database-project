from datetime import date
from decimal import Decimal, InvalidOperation
import csv
import io
import json

from flask import (
    Blueprint,
    render_template,
    request,
    abort,
    Response,
    jsonify,
    g
)

from Database.database import get_connection
from Model.inventory_model import Inventory
from Model.event_inventory_model import EventInventory
from Logic.authorization import require_admin, require_permission
from Logic.logic_utils import AuthenticationError, AuthorizationError


inventory_bp = Blueprint("inventory", __name__)

@inventory_bp.before_request
def authorize_inventory_request():
    identity = g.get("identity")
    if identity is None:
        abort(401)
    rules = {
        "index": ("inventory.view", True),
        "items": ("inventory.view", True),
        "detail": ("inventory.view", True),
        "new": ("inventory.create", True),
        "create": ("inventory.create", True),
        "edit_item": ("inventory.edit", True),
        "delete_item": ("inventory.delete", True),
        "create_category": ("inventory.manage_categories", True),
        "delete_category": ("inventory.manage_categories", True),
        "event_inventory": ("inventory.view", True),
        "available": ("inventory.view", True),
        "allocate": ("inventory.allocate", True),
        "edit_event": ("events.edit", True),
        "export_event": ("inventory.view", True),
    }
    rule = rules.get((request.endpoint or "").split(".")[-1])
    if rule is None:
        abort(403)
    permission, admin_only = rule
    try:
        check = require_admin if admin_only else require_permission
        check(identity.user_id, identity.session_version, permission)
        if request.endpoint == "inventory.edit_event":
            require_admin(identity.user_id, identity.session_version, "inventory.view")
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)



# ---------------------------------------------
# HELPERS
# ---------------------------------------------

def page(template, **context):
    """Render inventory templates using the authenticated header context."""
    return render_template(
        template, activeTab="inventory", **context
    )


def get_request_data():
    if request.is_json:
        return request.get_json(silent=True)
    return request.form


def error_response(message, redirect_endpoint="inventory.items"):
    # All form/API errors are returned to the page for a custom message box.
    return jsonify(success=False, error=str(message), message=str(message)), 400


def selected_categories(data):
    """Validate checkbox categories (also accepts JSON request arrays)."""
    if hasattr(data, "getlist"):
        values = data.getlist("categories")
    else:
        values = data.get("categories", data.get("category", []))
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        raise ValueError("Invalid category selection")
    names = list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))
    valid = set(Inventory.get_categories())
    if not names or any(name not in valid for name in names):
        raise ValueError("Select at least one valid category")
    return names


def category_list(value):
    """Normalize MySQL JSON values, including driver-returned strings."""
    if isinstance(value, list):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            result = json.loads(value)
            if isinstance(result, list):
                return result
        except (ValueError, TypeError):
            pass
        return [value] if value else []
    return []


def normalize_inventory_rows(rows):
    for item in rows:
        item["categories"] = category_list(item.get("category"))
    return rows


def parse_inventory_data(data, inventory_id=None):
    item_code = str(data.get("item_code", "")).strip()
    item_name = str(data.get("item_name", "")).strip()
    category = json.dumps(selected_categories(data), ensure_ascii=False)
    condition = str(data.get("item_condition", "Good")).strip()

    inventory_type = str(
        data.get("inventory_type", "donated")
    ).strip()

    stock_type = str(
        data.get("stock_type", "")
    ).strip() or None

    if not item_code or len(item_code) > 20:
        raise ValueError(
            "Item code is required and must be 20 characters or fewer"
        )

    if not item_name or len(item_name) > 150:
        raise ValueError(
            "Item name is required and must be 150 characters or fewer"
        )


    if condition not in ("New", "Good", "Fair", "Poor"):
        raise ValueError("Invalid item condition")

    if inventory_type not in ("donated", "general"):
        raise ValueError("Invalid inventory type")

    if inventory_type == "general":
        if stock_type not in ("reusable", "consumable"):
            raise ValueError(
                "General supplies must be reusable or consumable"
            )
    else:
        stock_type = None

    try:
        quantity = int(data.get("quantity", 1))
    except (ValueError, TypeError):
        raise ValueError("Quantity must be a whole number")

    if quantity < 0:
        raise ValueError("Quantity cannot be negative")

    received_value = data.get("date_received")

    try:
        received = (
            date.fromisoformat(str(received_value))
            if received_value
            else None
        )
    except (ValueError, TypeError):
        raise ValueError("Invalid date received")

    if inventory_type == "donated" and received is None:
        raise ValueError(
            "Date received is required for donated inventory"
        )

    donor_value = data.get("donor_id")

    try:
        donor_id = (
            int(donor_value)
            if donor_value not in (None, "")
            else None
        )
    except (ValueError, TypeError):
        raise ValueError("Invalid donor ID")

    if donor_id is not None and donor_id <= 0:
        raise ValueError("Invalid donor ID")

    if inventory_type == "general":
        donor_id = None

    notes = str(data.get("notes", "")).strip() or None

    return Inventory(
        id=inventory_id,
        item_code=item_code,
        item_name=item_name,
        category=category,
        quantity=quantity,
        item_condition=condition,
        date_received=received,
        donor_id=donor_id,
        notes=notes,
        inventory_type=inventory_type,
        stock_type=stock_type
    )


def get_donors():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT id, fullname
            FROM donors
            ORDER BY fullname ASC
        """)

        return cursor.fetchall()

    finally:
        cursor.close()
        conn.close()


# ---------------------------------------------
# HELPER: LOAD EVENT DASHBOARD DATA
# ---------------------------------------------

def get_dashboard_data():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                e.id,
                et.name AS event_name,
                et.slug AS event_type,
                e.location,
                e.event_date,
                e.status,
                e.event_budget,
                e.current_budget,
                e.current_costs,
                e.money_donated,
                e.total_donation_count,

                COALESCE(
                    SUM(
                        CASE
                            WHEN i.inventory_type = 'donated'
                            THEN ei.quantity_allocated
                            ELSE 0
                        END
                    ), 0
                ) AS donated_objects,

                COALESCE(
                    SUM(
                        CASE
                            WHEN i.inventory_type = 'donated'
                            THEN ei.quantity_distributed
                            ELSE 0
                        END
                    ), 0
                ) AS distributed_objects

            FROM events e

            JOIN event_types et
                ON et.id = e.type_id

            LEFT JOIN event_inventory ei
                ON ei.event_id = e.id

            LEFT JOIN inventory i
                ON i.id = ei.inventory_id

            GROUP BY
                e.id,
                et.name,
                et.slug,
                e.location,
                e.event_date,
                e.status,
                e.event_budget,
                e.current_budget,
                e.current_costs,
                e.money_donated,
                e.total_donation_count

            ORDER BY e.event_date DESC, e.id DESC
        """)

        events = cursor.fetchall()

        stats = {
            "totalEvents": len(events),
            "totalBudget": Decimal("0.00"),
            "totalCosts": Decimal("0.00"),
            "remainingBudget": Decimal("0.00"),
            "totalMoneyDonated": Decimal("0.00"),
            "totalObjectsDonated": 0,
            "totalObjectsDistributed": 0,
            "totalDonations": 0
        }

        for event in events:
            budget = event["event_budget"] or Decimal("0.00")
            costs = event["current_costs"] or Decimal("0.00")
            donated = event["money_donated"] or Decimal("0.00")

            event["remaining_budget"] = budget - costs

            event["budget_percent"] = (
                round(float(costs / budget) * 100, 1)
                if budget > 0
                else 0
            )

            stats["totalBudget"] += budget
            stats["totalCosts"] += costs
            stats["totalMoneyDonated"] += donated

            stats["totalObjectsDonated"] += int(
                event["donated_objects"] or 0
            )

            stats["totalObjectsDistributed"] += int(
                event["distributed_objects"] or 0
            )

            stats["totalDonations"] += int(
                event["total_donation_count"] or 0
            )

        stats["remainingBudget"] = (
            stats["totalBudget"] - stats["totalCosts"]
        )

        return events, stats

    finally:
        cursor.close()
        conn.close()


# ---------------------------------------------
# MAIN EVENT INVENTORY & BUDGET DASHBOARD
# ---------------------------------------------

@inventory_bp.get("/")
def index():
    events, stats = get_dashboard_data()

    return page(
        "inventory_page.html",
        events=events,
        stats=stats,
    )


# ---------------------------------------------
# VIEW ALL INVENTORY ITEMS
# ---------------------------------------------

@inventory_bp.get("/items")
def items():
    selected_category = request.args.get("category")
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "newest")

    inventory_type = request.args.get("inventory_type")
    stock_type = request.args.get("stock_type")

    if inventory_type not in (None, "", "donated", "general"):
        abort(400, description="Invalid inventory type")

    if stock_type not in (None, "", "reusable", "consumable"):
        abort(400, description="Invalid stock type")

    inventory_items = Inventory.get_all(
        category=None,
        search=search,
        sort=sort,
        inventory_type=inventory_type or None,
        stock_type=stock_type or None
    )

    normalize_inventory_rows(inventory_items)
    if selected_category:
        inventory_items = [item for item in inventory_items if selected_category in item["categories"]]

    all_items = Inventory.get_all()

    donated_items = [
        item for item in all_items
        if item["inventory_type"] == "donated"
    ]

    general_items = [
        item for item in all_items
        if item["inventory_type"] == "general"
    ]

    return page(
        "inventory_items.html",
        items=inventory_items,
        donors=get_donors(),
        categories=Inventory.get_categories(),
        filters={
            "category": selected_category,
            "q": search,
            "sort": sort,
            "inventory_type": inventory_type,
            "stock_type": stock_type
        },
        stats={
            "totalInventoryItems": len(all_items),
            "totalObjectsDonated": sum(
                int(item["quantity"])
                for item in donated_items
            ),
            "totalGeneralSupplies": sum(
                int(item["quantity"])
                for item in general_items
            ),
            "totalReusableSupplies": sum(
                int(item["quantity"])
                for item in general_items
                if item["stock_type"] == "reusable"
            ),
            "totalConsumableSupplies": sum(
                int(item["quantity"])
                for item in general_items
                if item["stock_type"] == "consumable"
            )
        },
    )


# ---------------------------------------------
# VIEW SINGLE INVENTORY ITEM
# ---------------------------------------------

@inventory_bp.get("/items/<int:inventory_id>")
def detail(inventory_id):
    item = Inventory.get_by_id(inventory_id)

    if item is None:
        abort(404)

    item["categories"] = category_list(item.get("category"))
    return page(
        "inventory_detail.html",
        item=item
    )


# ---------------------------------------------
# ADD INVENTORY ITEM FORM
# ---------------------------------------------

@inventory_bp.get("/new")
def new():
    return page(
        "inventory_form.html",
        categories=Inventory.get_categories(),
        donors=get_donors()
    )


# ---------------------------------------------
# CREATE INVENTORY ITEM
# ---------------------------------------------

@inventory_bp.post("/items")
def create():
    data = get_request_data()

    if data is None:
        return error_response("Invalid request body")

    try:
        item = parse_inventory_data(data)
        item.save()

    except (ValueError, TypeError) as exc:
        return error_response(str(exc))

    return jsonify(
        success=True,
        message="Inventory item added successfully.",
        id=item.id
    ), 201

# ---------------------------------------------
# UPDATE INVENTORY ITEM
# ---------------------------------------------

@inventory_bp.post("/items/<int:inventory_id>/edit")
def edit_item(inventory_id):
    existing_item = Inventory.get_by_id(inventory_id)

    if existing_item is None:
        abort(404)

    data = get_request_data()

    if data is None:
        return error_response("Invalid request body")

    try:
        item = parse_inventory_data(
            data,
            inventory_id=inventory_id
        )

        item.update()

    except (ValueError, TypeError) as exc:
        return error_response(str(exc))

    return jsonify(
        success=True,
        message="Inventory item updated successfully.",
        id=inventory_id
    ), 200

# ---------------------------------------------
# DELETE INVENTORY ITEM
# ---------------------------------------------

@inventory_bp.post("/items/<int:inventory_id>/delete")
def delete_item(inventory_id):
    try:
        deleted = Inventory.delete(inventory_id)

    except ValueError as exc:
        return error_response(str(exc))

    if not deleted:
        abort(404)

    return jsonify(
        success=True,
        message="Inventory item deleted successfully.",
        id=inventory_id
    ), 200

# ---------------------------------------------
# CREATE INVENTORY CATEGORY
# ---------------------------------------------

@inventory_bp.post("/categories")
def create_category():
    data = get_request_data()

    if data is None:
        return error_response("Invalid request body")

    category_name = str(
        data.get("name", "")
    ).strip()

    try:
        Inventory.create_category(category_name)

    except (ValueError, TypeError) as exc:
        return error_response(str(exc))

    return jsonify(
        success=True,
        message="Inventory category added successfully.",
        name=category_name
    ), 201

@inventory_bp.post("/categories/delete")
def delete_category():
    data = get_request_data()
    if data is None:
        return error_response("Invalid request body")

    category_name = str(data.get("name", "")).strip()
    if not category_name:
        return error_response("Please select a category to delete.")

    conn = get_connection()
    cursor = conn.cursor()
    try:
        # Lock the category row while checking whether it is in use.
        cursor.execute(
            "SELECT id FROM inventory_categories WHERE name = %s FOR UPDATE",
            (category_name,)
        )
        if cursor.fetchone() is None:
            conn.rollback()
            return error_response("Category not found.")

        cursor.execute(
            "SELECT COUNT(*) FROM inventory WHERE JSON_CONTAINS(category, JSON_QUOTE(%s), '$')",
            (category_name,)
        )
        item_count = cursor.fetchone()[0]
        if item_count:
            conn.rollback()
            return error_response(
                f"Cannot delete '{category_name}' because {item_count} inventory "
                f"item(s) use this category. Reassign those items first."
            )

        cursor.execute(
            "DELETE FROM inventory_categories WHERE name = %s",
            (category_name,)
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

    return jsonify(
        success=True,
        message=f"Category '{category_name}' deleted successfully.",
        name=category_name
    ), 200

# ---------------------------------------------
# VIEW INVENTORY ALLOCATED TO AN EVENT
# ---------------------------------------------

@inventory_bp.get("/events/<int:event_id>")
def event_inventory(event_id):
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT id
            FROM events
            WHERE id = %s
        """, (event_id,))

        if cursor.fetchone() is None:
            abort(404)

    finally:
        cursor.close()
        conn.close()

    allocated_items = EventInventory.get_by_event(event_id)

    return page(
        "event_inventory.html",
        eventId=event_id,
        items=allocated_items
    )


# ---------------------------------------------
# GET AVAILABLE INVENTORY
# ---------------------------------------------

@inventory_bp.get("/available")
def available():
    inventory_items = EventInventory.get_available_inventory()

    return jsonify(items=inventory_items), 200


# ---------------------------------------------
# ALLOCATE INVENTORY TO AN EVENT
# ---------------------------------------------

@inventory_bp.post("/allocate")
def allocate():
    data = get_request_data()

    if data is None:
        return error_response("Invalid request body")

    try:
        event_id = int(data["event_id"])
        inventory_id = int(data["inventory_id"])

        quantity_allocated = int(
            data["quantity_allocated"]
        )

        quantity_distributed = int(
            data.get("quantity_distributed", 0)
        )

        if event_id <= 0 or inventory_id <= 0:
            raise ValueError("Invalid event or inventory ID")

        if quantity_allocated < 0:
            raise ValueError(
                "Allocated quantity cannot be negative"
            )

        if quantity_distributed < 0:
            raise ValueError(
                "Distributed quantity cannot be negative"
            )

        if quantity_distributed > quantity_allocated:
            raise ValueError(
                "Distributed quantity cannot exceed allocated quantity"
            )

        allocation = EventInventory(
            event_id=event_id,
            inventory_id=inventory_id,
            quantity_allocated=quantity_allocated,
            quantity_distributed=quantity_distributed
        )

        allocation.save()

    except (KeyError, ValueError, TypeError) as exc:
        return error_response(str(exc), "inventory.index")

    return jsonify(
        success=True,
        message="Inventory allocation saved.",
        id=allocation.id,
        event_id=event_id
    ), 200

# ---------------------------------------------
# UPDATE EVENT FINANCIAL INFORMATION
# ---------------------------------------------

@inventory_bp.post("/events/<int:event_id>/edit")
def edit_event(event_id):
    data = get_request_data()

    if data is None:
        return jsonify(error="Invalid request body"), 400

    try:
        fields = (
            "event_budget",
            "current_budget",
            "current_costs",
            "money_donated"
        )

        amounts = {}

        for field in fields:
            raw = data.get(field)

            if raw is None or str(raw).strip() == "":
                raise ValueError(f"{field} is required")

            value = Decimal(str(raw))

            if not value.is_finite() or value < 0:
                raise ValueError(
                    f"{field} must be nonnegative"
                )

            if value > Decimal("99999999.99"):
                raise ValueError(
                    f"{field} exceeds the allowed amount"
                )

            amounts[field] = value.quantize(
                Decimal("0.01")
            )

        donation_count = int(
            data.get("total_donation_count", 0)
        )

        if donation_count < 0:
            raise ValueError(
                "Donation count cannot be negative"
            )

    except (
        ValueError,
        TypeError,
        InvalidOperation
    ) as exc:
        return jsonify(error=str(exc)), 400

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            UPDATE events
            SET
                event_budget = %s,
                current_budget = %s,
                current_costs = %s,
                money_donated = %s,
                total_donation_count = %s
            WHERE id = %s
        """, (
            amounts["event_budget"],
            amounts["current_budget"],
            amounts["current_costs"],
            amounts["money_donated"],
            donation_count,
            event_id
        ))

        if cursor.rowcount == 0:
            cursor.execute("""
                SELECT id
                FROM events
                WHERE id = %s
            """, (event_id,))

            if cursor.fetchone() is None:
                abort(404)

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        cursor.close()
        conn.close()

    return jsonify(
        success=True,
        message="Event budget updated successfully."
    ), 200

# ---------------------------------------------
# EXPORT EVENT FINANCIAL SUMMARY AS CSV
# ---------------------------------------------

@inventory_bp.get("/events/<int:event_id>/export")
def export_event(event_id):
    events, _ = get_dashboard_data()

    event = next(
        (
            event for event in events
            if event["id"] == event_id
        ),
        None
    )

    if event is None:
        abort(404)

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(["Field", "Value"])

    fields = {
        "Event ID": event["id"],
        "Event Name": event["event_name"],
        "Location": event["location"],
        "Event Date": event["event_date"],
        "Status": event["status"],
        "Event Budget": event["event_budget"],
        "Current Budget": event["current_budget"],
        "Current Costs": event["current_costs"],
        "Remaining Budget": event["remaining_budget"],
        "Money Donated": event["money_donated"],
        "Donation Count": event["total_donation_count"],
        "Objects Allocated": event["donated_objects"],
        "Objects Distributed": event["distributed_objects"]
    }

    for field, value in fields.items():
        writer.writerow([field, value])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
                f"attachment; filename=event_{event_id}_inventory.csv"
        }
    )