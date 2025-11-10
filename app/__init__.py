"""Application factory wiring together blueprints, login, and database."""

import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from dotenv import load_dotenv

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"

def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object("app.config.Config")
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager.init_app(app)

    from app.blueprints.auth.routes import auth_bp
    from app.blueprints.wealth.routes import wealth_bp
    from app.blueprints.health.routes import health_bp
    from app.blueprints.payments.routes import payments_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(wealth_bp, url_prefix="/wealth")
    app.register_blueprint(health_bp, url_prefix="/health")
    app.register_blueprint(payments_bp, url_prefix="/pay")

    @app.route("/")
    def index():
        from flask import render_template
        return render_template("index.html")

    @app.route("/dashboard")
    def dashboard():
        from flask_login import current_user
        from flask import render_template, redirect, url_for
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        return render_template("dashboard.html", user=current_user)

    return app
