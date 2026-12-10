"""Administrative dashboard and account management routes."""

from flask import Blueprint, abort, g, render_template

from Logic.authorization import require_admin
from Logic.account_management import get_admin_summary
from Logic.logic_utils import AuthenticationError, AuthorizationError


# ============================================================
# BLUEPRINT CONFIGURATION
# ============================================================

admin_bp = Blueprint("admin", __name__)


# ============================================================
# AUTHORIZATION
# ============================================================

def authorize_admin(permission_name):

    identity = g.get("identity")

    if identity is None:

        abort(401)

    try:

        return require_admin(
            user_id=identity.user_id,
            session_version=identity.session_version,
            permission_name=permission_name
        )

    except AuthenticationError:

        abort(401)

    except AuthorizationError:

        abort(403)


# ============================================================
# TEMPLATE HELPERS
# ============================================================

def page(template, active_tab="overview", **context):

    return render_template(
        template,
        activeTab=active_tab,
        **context
    )


# ============================================================
# ADMINISTRATION OVERVIEW
# ============================================================

@admin_bp.get("/")
def index():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        summary = get_admin_summary(
            user_id=identity.user_id,
            session_version=identity.session_version
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    return page(
        "admin_page.html",
        active_tab="overview",
        summary=summary
    )


# ============================================================
# USER MANAGEMENT PREVIEW
# ============================================================

@admin_bp.get("/users/")
def users():

    authorize_admin("users.manage")

    return page(
        "admin_users_page.html",
        active_tab="users",
        accounts=PREVIEW_ACCOUNTS
    )


# ============================================================
# VOLUNTEER APPLICATIONS PREVIEW
# ============================================================

@admin_bp.get("/applications/")
def applications():

    authorize_admin("users.manage")

    return page(
        "admin_applications.html",
        active_tab="applications"
    )


# ============================================================
# ROLES AND PERMISSIONS PREVIEW
# ============================================================

@admin_bp.get("/permissions/")
def permissions():

    authorize_admin("users.manage_permissions")

    return page(
        "admin_permissions.html",
        active_tab="permissions"
    )


# ============================================================
# PARTICIPATION RESTRICTIONS PREVIEW
# ============================================================

@admin_bp.get("/restrictions/")
def restrictions():

    authorize_admin("users.restrict")

    return page(
        "admin_restrictions.html",
        active_tab="restrictions"
    )


# ============================================================
# AUDIT LOG PREVIEW
# ============================================================

@admin_bp.get("/audit/")
def audit():

    authorize_admin("users.manage")

    return page(
        "admin_audit.html",
        active_tab="audit"
    )


# ============================================================
# INDIVIDUAL ACCOUNT DETAILS PREVIEW
# ============================================================

PREVIEW_ACCOUNTS = [('Alex Morgan','alex_demo','Admin','Active','Verified'),('Jordan Lee','jordan_demo','Volunteer','Active','Verified'),('Taylor Reed','taylor_demo','Donor','Active','Verified'),('Casey Brooks','casey_demo','Attendee','Pending','Unverified'),('Riley Quinn','riley_demo','Volunteer','Suspended','Verified'),('Sam Parker','sam_demo','Attendee','Disabled','Verified')]


@admin_bp.get("/users/preview/<username>/")
def user_details(username):

    authorize_admin("users.manage")

    account = next((row for row in PREVIEW_ACCOUNTS if row[1] == username), None)

    if account is None:
        abort(404)

    return page(
        "admin_user_details.html",
        active_tab="users",
        account=account
    )


# ============================================================
# SECONDARY ADMINISTRATION PREVIEWS
# ============================================================

@admin_bp.get("/account-links/")
def account_links():

    authorize_admin("users.manage")

    return page("admin_account_links.html", active_tab="overview")


@admin_bp.get("/contributors/")
def contributors():

    authorize_admin("users.manage_permissions")

    return page("admin_contributors.html", active_tab="overview")
