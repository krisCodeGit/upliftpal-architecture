"""Blueprint bootstrap for signup/login routes."""

from flask import Blueprint

auth_bp = Blueprint('auth', __name__, template_folder='../../templates/auth')
