from flask import Flask, render_template, request, redirect, url_for
from Controller.routes.event_routes import event_bp
from Controller.routes.donor_routes import donor_bp
from Controller.routes.volunteer_routes import volunteer_bp


def create_app():
    app = Flask(
        __name__,
        template_folder="View/templates",
        static_folder="View/static"
    )

    app.register_blueprint(
        event_bp,
        url_prefix="/events"
    )
    app.register_blueprint(donor_bp, url_prefix="/donors")
    app.register_blueprint(volunteer_bp, url_prefix="/volunteers")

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