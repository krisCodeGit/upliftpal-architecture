"""Stripe checkout helpers for premium upgrades."""

import stripe, os
from flask import render_template, request, redirect, url_for, flash, current_app
from flask_login import login_required
from . import payments_bp

@payments_bp.record_once
def _stripe_setup(state):
    # Configure Stripe key once when the blueprint registers
    stripe.api_key = state.app.config.get("STRIPE_SECRET_KEY") or os.getenv("STRIPE_SECRET_KEY", "")

@payments_bp.route("/checkout")
@login_required
def checkout():
    env_price = os.getenv("PREMIUM_PRICE_ID", "")
    price_id = request.args.get("price_id") or env_price
    if not price_id:
        flash("Stripe price id not configured.", "warning")
        return redirect(url_for("dashboard"))
    try:
        price = stripe.Price.retrieve(price_id)
    except Exception as exc:
        current_app.logger.error("Stripe price lookup failed id=%s error=%s", price_id, exc)
        flash("Stripe price lookup failed. Please try again in a moment.", "danger")
        return redirect(url_for("dashboard"))
    mode = "subscription" if (price or {}).get("type") == "recurring" else "payment"
    try:
        session = stripe.checkout.Session.create(
            mode=mode,
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=request.url_root.rstrip("/") + url_for("payments.success"),
            cancel_url=request.url_root.rstrip("/") + url_for("payments.cancel"),
        )
    except Exception as exc:
        current_app.logger.error("Stripe checkout session failed mode=%s price=%s error=%s", mode, price_id, exc)
        flash("Stripe checkout failed to start. Please try again shortly.", "danger")
        return redirect(url_for("dashboard"))
    return render_template("payments/checkout.html", checkout_url=session.url)

@payments_bp.route("/success")
@login_required
def success():
    flash("If payment succeeded, premium will be activated shortly.", "success")
    return render_template("payments/success.html")

@payments_bp.route("/cancel")
@login_required
def cancel():
    return render_template("payments/cancel.html")
