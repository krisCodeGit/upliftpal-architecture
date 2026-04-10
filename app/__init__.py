"""Sanitized Flask application factory used for public architecture examples."""

from __future__ import annotations

import os

from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from werkzeug.middleware.proxy_fix import ProxyFix

db = SQLAlchemy()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def create_app(test_config: dict | None = None) -> Flask:
    """Create a minimal public-safe reference service."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "development-only-secret"),
        SQLALCHEMY_DATABASE_URI=os.getenv(
            "DATABASE_URL",
            "sqlite:///instance/upliftpal_architecture.db",
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        AUDIT_LOGGING_ENABLED=_env_bool("AUDIT_LOGGING_ENABLED", True),
        AUDIT_MAX_EVENTS_PER_ACTION=int(
            os.getenv("AUDIT_MAX_EVENTS_PER_ACTION", "20")
        ),
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)

    if _env_bool("TRUST_PROXY_HEADERS", True):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)

    from .routes import public_bp

    app.register_blueprint(public_bp)
    return app
