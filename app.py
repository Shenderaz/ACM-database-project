from flask import Flask, render_template, request, redirect, url_for
from Controller.routes.event_routes import event_bp
from Controller.routes.inventory_routes import inventory_bp
from Controller.routes.attendee_routes import attendee_bp
from Controller.routes.donor_routes import donor_bp
from Controller.routes.volunteer_routes import volunteer_bp
from Controller.routes.statistics_routes import statistics_bp
from Controller.routes.guest_routes import guest_bp
from Controller.routes.admin_routes import admin_bp
from Database.setup_db import setup_database

def create_app():
    setup_database()

    app = Flask(
        __name__,
        template_folder="View/templates",
        static_folder="View/static"
    )
    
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

    # Register Administration routes
    app.register_blueprint(
        admin_bp,
        url_prefix="/admin"
    )

    # Default homepage: Login
    @app.get("/")
    def home():
        return render_template("Login.html")

    @app.post("/login")
    def login():
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not email or not password:
            return render_template(
                "Login.html",
                error="Please enter your email and password."
            ), 400

        # TODO: verify credentials once a users table exists in the schema.
        # For now, any submitted email/password continues to the events page.
        return redirect(url_for("events.index"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
