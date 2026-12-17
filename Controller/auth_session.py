"""Who is signed in: the session helpers shared by every route and template.

The browser's session cookie holds only two values, user_id and
session_version. Flask signs the cookie with SECRET_KEY so it cannot be
edited, and every request re-checks both values against the database
through Logic.authentication.validate_session. Raising session_version
(password reset, suspension) therefore signs a user out everywhere.
"""
import hmac
import secrets
from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from Logic.authentication import validate_session
from Logic.logic_utils import AccountAccessDenied, AuthenticationError
from Model.role_model import Role
from Model.user_model import User
from Model.user_profile_model import UserProfile


# Shown in the header when a user holds several roles: the highest one wins.
ROLE_DISPLAY_ORDER = ("Admin", "Volunteer", "Donor", "Attendee")


# ============================================================
# SIGNING IN AND OUT
# ============================================================

def start_session(result):
    """Store a fresh login. Clearing first gives the user a brand-new session."""
    session.clear()
    session.permanent = True
    session["user_id"] = result.user_id
    session["session_version"] = result.session_version


def end_session():
    session.clear()
    for name in ("auth_identity", "auth_user", "identity", "header_user",
                 "permissions", "account_access_denied"):
        g.pop(name, None)


# ============================================================
# THE SIGNED-IN USER
# ============================================================

def current_identity():
    """Return the AuthenticationResult for this request, or None for guests.

    Includes accounts without full access yet (unverified email, pending
    volunteer) so they can reach the verification and status pages.
    Cached on flask.g so the database is checked once per request.
    A session that is no longer valid is cleared.

    Not the same as g.identity, which Controller/auth_context.py sets only
    for accounts with full access and the staff pages rely on.
    """
    if "auth_identity" in g:
        return g.auth_identity

    g.auth_identity = None
    user_id = session.get("user_id")
    session_version = session.get("session_version")

    if user_id is not None:
        try:
            g.auth_identity = validate_session(user_id, session_version)
        except AccountAccessDenied as error:
            session.clear()
            g.account_access_denied = error.account_status
        except AuthenticationError:
            session.clear()

    return g.auth_identity


def current_user():
    """Header details for the signed-in user, or None for guests.

    adminView is on for every Admin for now (agreed default). The per-user
    toggle stored in user_preferences.admin_view_enabled is wired up later.
    It only changes what is shown; the backend permission checks decide
    what is allowed.
    """
    if "auth_user" in g:
        return g.auth_user

    g.auth_user = None
    identity = current_identity()

    if identity is None:
        return None

    account = User.get_by_id(identity.user_id) or {}
    profile = UserProfile.get_by_user_id(identity.user_id) or {}
    roles = Role.get_user_role_names(identity.user_id)

    first = (profile.get("first_name") or "").strip()
    last = (profile.get("last_name") or "").strip()
    username = account.get("username", "")
    full_name = f"{first} {last}".strip() or username
    initials = ((first[:1] + last[:1]) or username[:2]).upper()
    role = next((name for name in ROLE_DISPLAY_ORDER if name in roles), "User")
    is_admin = "Admin" in roles

    g.auth_user = {
        "id": identity.user_id,
        "initials": initials,
        "fullName": full_name,
        "username": username,
        "role": role,
        "roles": roles,
        "isAdmin": is_admin,
        "adminView": is_admin,
        "accountStatus": identity.account_status,
        "emailVerified": identity.email_verified,
        "hasFullAccess": identity.has_full_access,
    }
    return g.auth_user


def landing_url(identity):
    """Where a user goes after signing in, based on account status.

    Active + verified  -> the dashboard
    anything else      -> the account status page, which explains what is
                          still needed (email verification or volunteer
                          approval). Steps 3-5 replace it with the Email
                          Verification and Application Status pages.
    """
    if identity.has_full_access:
        return url_for("events.index")
    return url_for("auth.account_status")


# ============================================================
# ROUTE GUARDS
# ============================================================

def login_required(view):
    """Send guests to the login page and limited accounts to their status page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        identity = current_identity()
        if identity is None:
            if g.get("account_access_denied"):
                abort(401)
            return redirect(url_for("auth.login_form"))
        if not identity.has_full_access:
            return redirect(url_for("auth.account_status"))
        return view(*args, **kwargs)
    return wrapped


# ============================================================
# CSRF PROTECTION
# ============================================================
# A secret per session, put in a hidden field in each form. Another site
# can make a browser submit a form, but it cannot read this value, so a
# forged submission fails the check.

def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def check_csrf():
    sent = request.form.get("csrf_token", "")
    expected = session.get("_csrf", "")
    if not expected or not hmac.compare_digest(sent, expected):
        abort(400, "Your form expired. Please go back, refresh and try again.")
