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
        active_tab="users"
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
