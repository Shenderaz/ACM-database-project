from flask import Blueprint, request, abort
from Model.donor_model import Donor, TABLE_FIELDS

donor_bp = Blueprint("donors", __name__)


# List donors 
@donor_bp.get("/")
def index():
    donors = Donor.get_all(
        status=request.args.get("status"),
        search=request.args.get("q", "")
    )
    return [d.to_dict() for d in donors]


# View one donor
@donor_bp.get("/<int:donor_id>")
def detail(donor_id):
    donor = Donor.get_by_id(donor_id)
    if donor is None:
        abort(404)
    return donor.to_dict()


# Create a donor
@donor_bp.post("/")
def create():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("name") or not data.get("preferred_contact"):
        return {"error": "name and preferred_contact are required"}, 400

    donor = Donor(**{k: v for k, v in data.items() if k in TABLE_FIELDS})
    donor.save()
    return donor.to_dict(), 201


# Update a donor
@donor_bp.put("/<int:donor_id>")
def update(donor_id):
    donor = Donor.get_by_id(donor_id)
    if donor is None:
        abort(404)

    data = request.get_json(silent=True) or {}
    for k, v in data.items():
        if k in TABLE_FIELDS:
            setattr(donor, k, v)

    donor.save()
    return donor.to_dict()


# Delete a donor
@donor_bp.delete("/<int:donor_id>")
def delete(donor_id):
    if not Donor.delete(donor_id):
        abort(404)
    return {"message": "deleted"}
