"""Blueprint bootstrap for health dashboards and APIs."""

from flask import Blueprint

health_bp = Blueprint('health', __name__, template_folder='../../templates/health')
