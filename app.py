import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask

from Controller.auth_session import csrf_token, current_user
from Controller.routes.auth_routes import auth_bp
from Controller.routes.event_routes import event_bp
from Controller.routes.inventory_routes import inventory_bp
from Controller.routes.attendee_routes import attendee_bp
from Controller.routes.donor_routes import donor_bp
from Controller.routes.volunteer_routes import volunteer_bp
from Controller.routes.statistics_routes import statistics_bp
from Controller.routes.guest_routes import guest_bp
from Database.setup_db import setup_database

load_dotenv()

def create_app():
    setup_database()

    app = Flask(
        __name__,
        template_folder="View/templates",
        static_folder="View/static"
    )

    # Signs the session cookie so users cannot edit who they are.
    # Generate one with:  python3 -c "import secrets; print(secrets.token_hex(32))"
    # and put it in .env as SECRET_KEY=...  Never commit it.
    # Without one, a temporary random key is used: the app still runs, but
    # everyone is signed out whenever the server restarts.
    secret_key = os.getenv("SECRET_KEY", "")
    if len(secret_key) < 32:
        secret_key = secrets.token_hex(32)
        print("WARNING: SECRET_KEY is not set in .env, so a temporary key is "
              "being used. Logins will reset when the server restarts.")

    app.config.update(
        SECRET_KEY=secret_key,
        SESSION_COOKIE_HTTPONLY=True,      # page scripts cannot read the cookie
        SESSION_COOKIE_SAMESITE="Lax",     # not sent on most cross-site requests
        SESSION_COOKIE_SECURE=os.getenv("APP_BASE_URL", "").startswith("https://"),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )

    # Available in every template: {{ csrf_token() }} and current_user()
    app.jinja_env.globals.update(
        csrf_token=csrf_token,
        current_user=current_user,
    )

    # Login, logout and account status ("/" is the login page)
    app.register_blueprint(auth_bp)
    
    # Register Events routes
    app.register_blueprint(
        event_bp,
        url_prefix="/events"
    )
    app.register_blueprint(donor_bp, url_prefix="/donors")
    app.register_blueprint(volunteer_bp, url_prefix="/volunteers")

    # Register Inventory and Event Inventory routes
    app.register_blueprint(
        inventory_bp,
        url_prefix="/inventory"
    )

    # Register Attendees routes
    app.register_blueprint(
        attendee_bp,
        url_prefix="/attendees"
    )

    # Register Statistics routes
    app.register_blueprint(
        statistics_bp,
        url_prefix="/statistics"
    )

    # Register the public Guest pages (no login needed)
    app.register_blueprint(
        guest_bp,
        url_prefix="/guest"
    )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
