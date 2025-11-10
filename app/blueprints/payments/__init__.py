"""Blueprint bootstrap for payment and Stripe endpoints."""

from flask import Blueprint

payments_bp = Blueprint('payments', __name__, template_folder='../../templates/payments')
