"""Local-only demonstration server; never deploy this launcher."""
from secrets import token_urlsafe
from hmac import compare_digest
from flask import abort, g, redirect, request, session, url_for, render_template_string
from Logic.authentication import authenticate_user
from Logic.authorization import require_role
from Logic.logic_utils import AuthenticationError, AuthorizationError
from Controller.auth_context import register_auth_context


def main():
    from app import app
    app.config.update(SECRET_KEY=token_urlsafe(48), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Strict", DEBUG=False)
    register_auth_context(app)

    @app.before_request
    def protect_demo():
        if request.remote_addr != "127.0.0.1" or request.host != "127.0.0.1:5000":
            abort(403)
        if request.endpoint in {"dev_login", "static"}:
            return
        if request.endpoint == "login" or request.endpoint == "home":
            return redirect(url_for("dev_login"))
        if not g.identity:
            if request.method == "GET":
                return redirect(url_for("dev_login"))
            abort(401)
        try:
            require_role(g.identity.user_id, g.identity.session_version, "Admin")
        except (AuthenticationError, AuthorizationError):
            abort(403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("Origin") != "http://127.0.0.1:5000":
                abort(403)

    @app.route("/_dev/login", methods=["GET", "POST"])
    def dev_login():
        error = None
        if request.method == "POST":
            token = session.get("dev_csrf", "")
            if not token or not compare_digest(token, request.form.get("csrf", "")):
                abort(403)
            try:
                identity = authenticate_user(request.form.get("identifier", ""), request.form.get("password", ""))
                require_role(identity.user_id, identity.session_version, "Admin")
            except (AuthenticationError, AuthorizationError):
                error = "Invalid credentials or ineligible Administrator account."
            else:
                session.clear()
                session.update(user_id=identity.user_id, session_version=identity.session_version)
                return redirect(url_for("events.index"))
        session["dev_csrf"] = token_urlsafe(32)
        return render_template_string('''<!doctype html><html lang="en"><meta charset="utf-8"><title>ACM local development login</title><h1>ACM local development login</h1>{% if error %}<p>{{ error }}</p>{% endif %}<form method="post"><input type="hidden" name="csrf" value="{{ token }}"><p><label>Username or email <input name="identifier" required autocomplete="username"></label></p><p><label>Password <input type="password" name="password" required autocomplete="current-password"></label></p><button>Sign in</button></form></html>''', error=error, token=session["dev_csrf"])

    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
