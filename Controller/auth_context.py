"""Shared authenticated identity for ACM controllers and templates."""
from flask import g, session
from Logic.authorization import require_full_access
from Logic.logic_utils import AuthenticationError, AuthorizationError
from Model.user_model import User
from Model.user_profile_model import UserProfile
from Model.role_model import Role
from Model.permission_model import Permission

ORG = {"shortName": "ACM", "name": "ACM"}


def load_identity():
    g.identity = None
    g.header_user = None
    g.permissions = frozenset()
    if "user_id" not in session and "session_version" not in session:
        return
    try:
        identity = require_full_access(session.get("user_id"), session.get("session_version"))
    except (AuthenticationError, AuthorizationError):
        session.pop("user_id", None)
        session.pop("session_version", None)
        return
    account = User.get_by_id(identity.user_id)
    if not account or account["session_version"] != identity.session_version:
        session.pop("user_id", None)
        session.pop("session_version", None)
        return
    profile = UserProfile.get_by_user_id(identity.user_id) or {}
    roles = Role.get_user_role_names(identity.user_id)
    permissions = frozenset(Permission.get_effective_permission_names(identity.user_id))
    name = " ".join(filter(None, (profile.get("first_name"), profile.get("last_name")))) or account["username"]
    g.identity = identity
    g.permissions = permissions
    g.header_user = {"initials": "".join(part[0] for part in name.split()[:2]).upper(),
                     "fullName": name, "username": account["username"],
                     "role": ", ".join(roles), "isAdmin": "Admin" in roles}


def register_auth_context(app):
    app.before_request(load_identity)

    @app.context_processor
    def authenticated_context():
        return {
            "org": ORG,
            "user": g.get("header_user"),
            "authenticated_user": g.get("header_user"),
            "effective_permissions": g.get("permissions", frozenset())
        }
