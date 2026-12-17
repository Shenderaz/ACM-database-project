"""Administrative dashboard and account management routes."""

from flask import Blueprint, abort, g, render_template, request, redirect, url_for, flash, get_flashed_messages

from Controller.auth_session import csrf_token, check_csrf

from Logic.authorization import require_admin
from Logic.account_management import get_admin_summary, get_admin_users, get_admin_user_details, suspend_account, disable_account, restore_account, assign_account_role, remove_account_role, get_admin_volunteer_applications, get_core_role_permission_reference
from Logic.account_management import get_protected_permission_reference, get_permission_accounts, get_contributor_accounts, get_account_permission_page, set_account_permission_override
from Logic.contributor_management import (get_contributor_management_page, get_contributor_role,
    get_contributor_categories, create_contributor_role, update_contributor_role,
    set_contributor_role_active, create_contributor_category, update_contributor_category,
    set_contributor_role_category, get_contributor_permission_page,
    set_contributor_role_permission, get_account_contributor_page,
    assign_contributor_role, remove_contributor_role, set_primary_contributor_role)
from Logic.organization_settings import (
    get_organization_settings,
    update_organization_settings
)
from Logic.logic_utils import AuthenticationError, AuthorizationError, ValidationError, NotFoundError, ConflictError


# BLUEPRINT CONFIGURATION

admin_bp = Blueprint("admin", __name__)


# AUTHORIZATION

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


# TEMPLATE HELPERS

def page(template, active_tab="overview", **context):

    return render_template(
        template,
        activeTab=active_tab,
        **context
    )


# ADMINISTRATION OVERVIEW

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


# USER MANAGEMENT

@admin_bp.get("/users/")
def users():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        verified = request.args.get("email_verified", "")

        if verified not in ("", "true", "false"):
            
            raise ValidationError(
                "Invalid email verification filter."
            )

        listing = get_admin_users(
            user_id=identity.user_id,
            session_version=identity.session_version,
            search=request.args.get("search", ""),
            account_status=request.args.get("account_status") or None,
            role_name=request.args.get("role_name") or None,
            email_verified=None if not verified else verified == "true",
            sort=request.args.get("sort", "newest"),
            page=int(request.args.get("page", "1")),
            page_size=25
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except (ValidationError, ValueError):
        abort(400)

    return page(
        "admin_users_page.html",
        active_tab="users",
        **listing
    )


# VOLUNTEER APPLICATIONS

@admin_bp.get("/applications/")
def applications():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        listing = get_admin_volunteer_applications(
            user_id=identity.user_id,
            session_version=identity.session_version,
            search=request.args.get("search", ""),
            application_status=request.args.get("application_status") or None,
            account_status=request.args.get("account_status") or None,
            sort=request.args.get("sort", "pending_first"),
            page=int(request.args.get("page", "1")),
            page_size=25
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except (ValidationError, ValueError):
        abort(400)

    return page(
        "admin_applications.html",
        active_tab="applications",
        **listing
    )


# ROLES AND PERMISSIONS PREVIEW

@admin_bp.get("/permissions/")
def permissions():

    authorize_admin("users.manage_permissions")

    return page(
        "admin_permissions.html",
        active_tab="permissions"
    )


# PARTICIPATION RESTRICTIONS PREVIEW

@admin_bp.get("/restrictions/")
def restrictions():

    authorize_admin("users.restrict")

    return page(
        "admin_restrictions.html",
        active_tab="restrictions"
    )


# AUDIT LOG PREVIEW

@admin_bp.get("/audit/")
def audit():

    authorize_admin("users.manage")

    return page(
        "admin_audit.html",
        active_tab="audit"
    )


# INDIVIDUAL ACCOUNT DETAILS

@admin_bp.get("/users/<int:target_user_id>/")
def user_details(target_user_id, role_warning=None):

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        account = get_admin_user_details(
            user_id=identity.user_id,
            session_version=identity.session_version,
            target_user_id=target_user_id
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except ValidationError:
        abort(400)

    except NotFoundError:
        abort(404)

    return page(
        "admin_user_details.html",
        active_tab="users",
        account=account,
        account_csrf_token=csrf_token(),
        role_warning=role_warning
    )


# ACCOUNT LIFECYCLE ACTIONS

@admin_bp.post("/users/<int:target_user_id>/status/")
def change_user_status(target_user_id):

    identity = g.get("identity")

    if identity is None:
        abort(401)

    authorize_admin("users.manage")
    check_csrf()

    actions = {
        "suspend": suspend_account,
        "disable": disable_account,
        "restore": restore_account
    }

    action = actions.get(request.form.get("action"))

    if action is None:
        abort(400)

    try:

        action(
            user_id=identity.user_id,
            session_version=identity.session_version,
            target_user_id=target_user_id
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except ValidationError:
        abort(400)

    except NotFoundError:
        abort(404)

    except ConflictError as error:
        abort(409, str(error))

    return redirect(
        url_for("admin.user_details", target_user_id=target_user_id),
        code=303
    )


# ACCOUNT ROLE ACTIONS

@admin_bp.post("/users/<int:target_user_id>/roles/")
def change_user_role(target_user_id):

    identity = g.get("identity")

    if identity is None:
        abort(401)

    authorize_admin("users.manage")
    check_csrf()

    actions = {
        "assign": assign_account_role,
        "remove": remove_account_role
    }

    action = actions.get(request.form.get("action"))

    if action is None:
        abort(400)

    role_name = request.form.get("role_name", "")

    try:

        action(
            user_id=identity.user_id,
            session_version=identity.session_version,
            target_user_id=target_user_id,
            role_name=role_name
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError as error:
        if (
            action is assign_account_role
            and role_name == "Volunteer"
            and str(error) == (
                "The Volunteer role must be assigned "
                "through application approval."
            )
        ):
            return user_details(
                target_user_id,
                role_warning=str(error)
            ), 403

        abort(403)

    except ValidationError:
        abort(400)

    except NotFoundError:
        abort(404)

    except ConflictError as error:
        abort(409, str(error))

    return redirect(
        url_for("admin.user_details", target_user_id=target_user_id),
        code=303
    )


# SECONDARY ADMINISTRATION PREVIEWS

@admin_bp.get("/account-links/")
def account_links():

    authorize_admin("users.manage")

    return page("admin_account_links.html", active_tab="overview")


@admin_bp.get("/contributors/")
def contributors():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:
        details = get_contributor_management_page(identity.user_id, identity.session_version)

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    return page("admin_contributors.html", active_tab="contributors", **details)


# CORE ROLE PERMISSION REFERENCE

@admin_bp.get("/permissions/core-roles/")
def core_role_permissions():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        reference = get_core_role_permission_reference(
            user_id=identity.user_id,
            session_version=identity.session_version
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    return page(
        "admin_core_role_permissions.html",
        active_tab="permissions",
        **reference
    )


# PROTECTED PERMISSION REFERENCE

@admin_bp.get("/permissions/protected/")
def protected_permissions():

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:

        reference = get_protected_permission_reference(
            user_id=identity.user_id,
            session_version=identity.session_version
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    return page(
        "admin_protected_permissions.html",
        active_tab="permissions",
        **reference
    )


# SHARED ACCOUNT DIRECTORY

def _account_directory(mode, permission_name, retrieve):

    authorize_admin(permission_name)
    identity = g.identity

    try:

        verified = request.args.get("email_verified", "")

        if verified not in ("", "true", "false"):
            raise ValidationError("Invalid email verification filter.")

        listing = retrieve(
            user_id=identity.user_id,
            session_version=identity.session_version,
            search=request.args.get("search", ""),
            account_status=request.args.get("account_status") or None,
            role_name=request.args.get("role_name") or None,
            email_verified=None if not verified else verified == "true",
            sort=request.args.get("sort", "newest"),
            page=int(request.args.get("page", "1")),
            page_size=25
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except (ValidationError, ValueError):
        abort(400)

    return page(
        "admin_account_directory.html",
        active_tab="permissions" if mode == "permissions" else "contributors",
        directory_mode=mode,
        **listing
    )


@admin_bp.get("/permissions/accounts/")
def permission_accounts():

    return _account_directory(
        "permissions", "users.manage_permissions", get_permission_accounts
    )


@admin_bp.get("/contributors/accounts/")
def contributor_accounts():

    return _account_directory(
        "contributors", "contributors.assign_roles", get_contributor_accounts
    )


# INDIVIDUAL ACCOUNT PERMISSION DETAILS

@admin_bp.get("/permissions/accounts/<int:target_user_id>/")
def account_permission_details(target_user_id):

    identity = g.get("identity")

    if identity is None:
        abort(401)

    try:
        details = get_account_permission_page(
            user_id=identity.user_id,
            session_version=identity.session_version,
            target_user_id=target_user_id
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except ValidationError:
        abort(400)

    except NotFoundError:
        abort(404)

    return page(
        "admin_account_permission_details.html",
        active_tab="permissions",
        permission_csrf_token=csrf_token(),
        permission_messages=get_flashed_messages(category_filter=["permission_success", "permission_error"], with_categories=True),
        **details
    )


# INDIVIDUAL PERMISSION OVERRIDES

@admin_bp.post("/permissions/accounts/<int:target_user_id>/override/")
def change_account_permission_override(target_user_id):

    authorize_admin("users.manage_permissions")
    check_csrf()

    identity = g.identity

    try:
        result = set_account_permission_override(
            user_id=identity.user_id,
            session_version=identity.session_version,
            target_user_id=target_user_id,
            permission_name=request.form.get("permission_name", ""),
            override_state=request.form.get("override_state", "")
        )

    except AuthenticationError:
        abort(401)

    except AuthorizationError:
        abort(403)

    except NotFoundError:
        abort(404)

    except (ValidationError, ConflictError) as error:
        flash(str(error), "permission_error")

    else:
        flash(
            "Permission override updated." if result.changed else "No permission changes were needed.",
            "permission_success"
        )

    return redirect(
        url_for("admin.account_permission_details", target_user_id=target_user_id),
        code=303
    )


# CONTRIBUTOR ROLE MANAGEMENT

@admin_bp.get("/contributors/roles/new/")
@admin_bp.get("/contributors/roles/<int:role_id>/")
def contributor_role_editor(role_id=None):

    authorize_admin("contributors.manage_roles")
    identity = g.identity

    try:
        role = get_contributor_role(identity.user_id, identity.session_version, role_id) if role_id is not None else None
        categories = get_contributor_categories(identity.user_id, identity.session_version)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except ValidationError:
        abort(400)
    except NotFoundError:
        abort(404)

    return page(
        "admin_contributor_role_editor.html",
        active_tab="contributors",
        role=role,
        categories=categories,
        contributor_csrf_token=csrf_token(),
        contributor_messages=get_flashed_messages(with_categories=True, category_filter=["permission_success", "permission_error"])
    )


@admin_bp.post("/contributors/roles/new/")
@admin_bp.post("/contributors/roles/<int:role_id>/")
def save_contributor_role(role_id=None):

    authorize_admin("contributors.manage_roles")
    check_csrf()
    identity = g.identity
    action = request.form.get("action")

    try:
        if action == "save":
            fields = dict(name=request.form.get("name", ""), staffing_type=request.form.get("staffing_type", ""),
                          description=request.form.get("description"), staffing_notes=request.form.get("staffing_notes"))
            if role_id is None:
                role_id = create_contributor_role(identity.user_id, identity.session_version, **fields)
            else:
                update_contributor_role(identity.user_id, identity.session_version, role_id, **fields)
        elif role_id is not None and action in ("activate", "deactivate"):
            set_contributor_role_active(identity.user_id, identity.session_version, role_id, action == "activate")
        elif role_id is not None and action in ("assign_category", "remove_category"):
            try:
                category_id = int(request.form.get("category_id", ""))
            except ValueError:
                raise ValidationError("Select a valid category.")
            set_contributor_role_category(identity.user_id, identity.session_version, role_id, category_id, action == "assign_category")
        else:
            abort(400)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except NotFoundError:
        abort(404)
    except (ValidationError, ConflictError) as error:
        flash(str(error), "permission_error")
    else:
        flash("Contributor role saved.", "permission_success")

    return redirect(url_for("admin.contributor_role_editor", role_id=role_id), code=303)


@admin_bp.get("/contributors/categories/")
def contributor_categories():

    authorize_admin("contributors.manage_roles")
    identity = g.identity
    try:
        categories = get_contributor_categories(identity.user_id, identity.session_version)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)

    return page("admin_contributor_categories.html", active_tab="contributors", categories=categories,
                contributor_csrf_token=csrf_token(), contributor_messages=get_flashed_messages(with_categories=True, category_filter=["permission_success", "permission_error"]))


@admin_bp.post("/contributors/categories/")
def save_contributor_category():

    authorize_admin("contributors.manage_roles")
    check_csrf()
    identity = g.identity
    try:
        fields = dict(name=request.form.get("name", ""), category_type=request.form.get("category_type", ""), description=request.form.get("description"))
        category_id = request.form.get("category_id", "")
        if category_id:
            try:
                category_id = int(category_id)
            except ValueError:
                raise ValidationError("Invalid category.")
            update_contributor_category(identity.user_id, identity.session_version, category_id, **fields)
        else:
            create_contributor_category(identity.user_id, identity.session_version, **fields)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except NotFoundError:
        abort(404)
    except (ValidationError, ConflictError) as error:
        flash(str(error), "permission_error")
    else:
        flash("Contributor category saved.", "permission_success")

    return redirect(url_for("admin.contributor_categories"), code=303)


# CONTRIBUTOR ROLE PERMISSIONS

@admin_bp.get("/contributors/roles/<int:role_id>/permissions/")
def contributor_role_permissions(role_id):

    authorize_admin("contributors.manage_permissions")
    identity = g.identity
    try:
        details = get_contributor_permission_page(identity.user_id, identity.session_version, role_id)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except ValidationError:
        abort(400)
    except NotFoundError:
        abort(404)

    return page("admin_contributor_role_permissions.html", active_tab="contributors",
                contributor_csrf_token=csrf_token(),
                contributor_messages=get_flashed_messages(with_categories=True, category_filter=["permission_success", "permission_error"]),
                **details)


@admin_bp.post("/contributors/roles/<int:role_id>/permissions/")
def save_contributor_role_permission(role_id):

    authorize_admin("contributors.manage_permissions")
    check_csrf()
    identity = g.identity
    action = request.form.get("action")
    if action not in ("grant", "revoke"):
        abort(400)
    try:
        changed = set_contributor_role_permission(identity.user_id, identity.session_version,
            role_id, request.form.get("permission_name", ""), action == "grant")
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except NotFoundError:
        abort(404)
    except (ValidationError, ConflictError) as error:
        flash(str(error), "permission_error")
    else:
        flash("Contributor permission updated." if changed else "No changes were needed.", "permission_success")

    return redirect(url_for("admin.contributor_role_permissions", role_id=role_id), code=303)


# ACCOUNT CONTRIBUTOR ASSIGNMENTS

@admin_bp.get("/contributors/accounts/<int:target_user_id>/")
def account_contributor_roles(target_user_id):

    authorize_admin("contributors.assign_roles")
    identity = g.identity
    try:
        details = get_account_contributor_page(identity.user_id, identity.session_version, target_user_id)
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except ValidationError:
        abort(400)
    except NotFoundError:
        abort(404)

    return page("admin_account_contributor_roles.html", active_tab="contributors",
                contributor_csrf_token=csrf_token(),
                contributor_messages=get_flashed_messages(with_categories=True, category_filter=["permission_success", "permission_error"]),
                **details)


@admin_bp.post("/contributors/accounts/<int:target_user_id>/")
def change_account_contributor_role(target_user_id):

    authorize_admin("contributors.assign_roles")
    check_csrf()
    identity = g.identity
    action = request.form.get("action")
    if action not in ("assign", "remove", "primary", "clear_primary"):
        abort(400)
    try:
        try:
            role_id = int(request.form.get("role_id", ""))
        except ValueError:
            raise ValidationError("Invalid contributor role.")
        args = (identity.user_id, identity.session_version, target_user_id, role_id)
        if action == "assign":
            changed = assign_contributor_role(*args, is_primary=request.form.get("is_primary") == "true")
        elif action == "remove":
            changed = remove_contributor_role(*args)
        else:
            changed = set_primary_contributor_role(*args, is_primary=action == "primary")
    except AuthenticationError:
        abort(401)
    except AuthorizationError:
        abort(403)
    except NotFoundError:
        abort(404)
    except (ValidationError, ConflictError) as error:
        flash(str(error), "permission_error")
    else:
        flash("Contributor assignment updated." if changed else "No changes were needed.", "permission_success")

    return redirect(url_for("admin.account_contributor_roles", target_user_id=target_user_id), code=303)


# ORGANIZATION SETTINGS

@admin_bp.get("/settings/")
def organization_settings():

    authorize_admin("organization.manage_settings")

    identity = g.identity

    try:

        settings = get_organization_settings(
            user_id=identity.user_id,
            session_version=identity.session_version
        )

    except AuthenticationError:

        abort(401)

    except AuthorizationError:

        abort(403)

    return page(
        "admin_organization_settings.html",
        active_tab="settings",
        settings=settings,
        organization_csrf_token=csrf_token(),
        organization_messages=get_flashed_messages(
            with_categories=True,
            category_filter=["organization_success", "organization_error"]
        )
    )


@admin_bp.post("/settings/")
def save_organization_settings():

    authorize_admin("organization.manage_settings")

    check_csrf()

    identity = g.identity

    if any(field not in request.form for field in (
        "support_email", "support_phone", "support_contact_visible", "support_status"
    )) or request.form["support_contact_visible"] not in ("true", "false"):

        abort(400)

    try:

        changed = update_organization_settings(
            user_id=identity.user_id,
            session_version=identity.session_version,
            support_email=request.form["support_email"],
            support_phone=request.form["support_phone"],
            support_contact_visible=request.form["support_contact_visible"] == "true",
            support_status=request.form["support_status"]
        )

    except AuthenticationError:

        abort(401)

    except AuthorizationError:

        abort(403)

    except ValidationError as error:

        flash(str(error), "organization_error")

    else:

        flash(
            "Organization settings saved." if changed else "No changes were needed.",
            "organization_success"
        )

    return redirect(url_for("admin.organization_settings"), code=303)
