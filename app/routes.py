"""Public routes for the sanitized architecture reference service."""

from __future__ import annotations

from flask import Blueprint, jsonify
from sqlalchemy import text

from app import db

public_bp = Blueprint("public", __name__)


@public_bp.get("/")
def index():
    return jsonify(
        {
            "name": "upliftpal_architecture",
            "description": (
                "Sanitized reference service that illustrates deployment, "
                "health checks, and audit logging without exposing "
                "proprietary product logic."
            ),
            "docs": [
                "docs/architecture.md",
                "docs/operability.md",
                "docs/public-scope.md",
            ],
        }
    )


@public_bp.get("/healthz")
def healthz():
    return jsonify({"status": "ok"}), 200


@public_bp.get("/readyz")
def readyz():
    db.session.execute(text("SELECT 1"))
    return jsonify({"status": "ready"}), 200


@public_bp.get("/architecture")
def architecture():
    return jsonify(
        {
            "edge": ["Cloudflare", "Nginx"],
            "application": ["Gunicorn", "Flask"],
            "state": ["SQLite", "structured logs"],
            "principles": [
                "environment-driven configuration",
                "multi-worker safety",
                "shared state over in-memory state",
                "health and readiness signaling",
            ],
        }
    )
