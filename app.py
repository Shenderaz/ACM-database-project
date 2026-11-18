from flask import Flask, render_template

from Controller.routes.event_routes import event_bp
from Controller.routes.inventory_routes import inventory_bp
from Controller.routes.attendee_routes import attendee_bp
from Controller.routes.donor_routes import donor_bp
from Controller.routes.volunteer_routes import volunteer_bp


def create_app():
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

    # Default homepage: Login
    @app.get("/")
    def home():
        return render_template("Login.html")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
