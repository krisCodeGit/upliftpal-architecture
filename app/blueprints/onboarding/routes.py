"""Onboarding routes."""

from flask import render_template, request, redirect, url_for
from flask_login import login_required

from . import onboarding_bp


@onboarding_bp.route("/future-self-prompt", methods=["GET", "POST"])
@login_required
def future_self_prompt():
    """Full-screen prompt asking new users if they want to see their Future Self."""
    if request.method == "POST":
        # All new users start with Foundation profile (default in model).
        # They can switch to Market Operator anytime in Settings.
        return redirect(url_for("dashboard"))
    return render_template("onboarding/future_self_prompt.html")


