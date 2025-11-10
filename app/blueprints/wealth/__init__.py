"""Blueprint bootstrap for all wealth-facing routes."""

from flask import Blueprint

wealth_bp = Blueprint('wealth', __name__, template_folder='../../templates/wealth')
