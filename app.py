from flask import Flask
from Controller.routes.event_routes import event_bp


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

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)