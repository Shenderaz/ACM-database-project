from flask import Blueprint, request, abort
from Model.volunteer_model import Volunteer, TABLE_FIELDS

volunteer_bp = Blueprint("volunteers", __name__)


# List volunteers
@volunteer_bp.get("/")
def index():
    volunteers = Volunteer.get_all(
        status=request.args.get("status"),
        search=request.args.get("q", "")
    )
    return [v.to_dict() for v in volunteers]


# View one volunteer
@volunteer_bp.get("/<int:volunteer_id>")
def detail(volunteer_id):
    volunteer = Volunteer.get_by_id(volunteer_id)
    if volunteer is None:
        abort(404)
    return volunteer.to_dict()


# Create a volunteer
@volunteer_bp.post("/")
def create():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("name") or not data.get("preferred_contact"):
        return {"error": "name and preferred_contact are required"}, 400

    volunteer = Volunteer(**{k: v for k, v in data.items() if k in TABLE_FIELDS})
    volunteer.save()
    return volunteer.to_dict(), 201


# Update a volunteer
@volunteer_bp.put("/<int:volunteer_id>")
def update(volunteer_id):
    volunteer = Volunteer.get_by_id(volunteer_id)
    if volunteer is None:
        abort(404)

    data = request.get_json(silent=True) or {}
    for k, v in data.items():
        if k in TABLE_FIELDS:
            setattr(volunteer, k, v)

    volunteer.save()
    return volunteer.to_dict()


# Delete a volunteer
@volunteer_bp.delete("/<int:volunteer_id>")
def delete(volunteer_id):
    if not Volunteer.delete(volunteer_id):
        abort(404)
    return {"message": "deleted"}
