from flask import Flask, render_template
from Controller.routes.event_routes import event_bp
from Controller.routes.donor_routes import donor_bp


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

    app.register_blueprint(
        donor_bp,
        url_prefix="/donors"
    )

    # Default homepage: Login
    @app.get("/")
    def home():
        return render_template("Login.html")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)   
    
    

 


 
 
 
 
 
 
 
