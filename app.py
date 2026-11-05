from flask import Flask

from routes.event_routes import event_bp
from routes.event_type_routes import event_type_bp

def create_app():
    app = Flask(__name__)

    app.register_blueprint(
        event_bp,
        url_prefix="/api/events"
    )

    app.register_blueprint(
        event_type_bp,
        url_prefix="/api/event-types"
    )

    return app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)