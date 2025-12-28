"""Events API blueprint."""

from flask import Blueprint

events_api_bp = Blueprint("events_api", __name__)

from . import routes  # noqa: E402,F401
