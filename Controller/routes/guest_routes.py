from flask import Blueprint, render_template

from Controller.auth_context import ORG
from Controller.routes.event_routes import event_list_context

guest_bp = Blueprint("guest", __name__)


# Public events page for guests (visitors who are not logged in).
# This is the only page guests can reach. It shows the same event
# information staff see, but nothing that changes data: no New Event,
# no Edit buttons, no Event History, and no links to staff pages.
@guest_bp.get("/events")
def events():
    return render_template(
        "event_page.html",
        org=ORG,
        user=None,
        isGuest=True,
        activeTab="events",
        **event_list_context()
    )
