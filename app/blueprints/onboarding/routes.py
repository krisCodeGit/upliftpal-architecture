"""Onboarding routes for profile selection."""

from flask import render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user

from app import db
from app.audit import log_audit_event
from app.models import Preference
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


@onboarding_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile_picker():
    prefs = current_user.preferences
    if prefs is None:
        prefs = Preference(user=current_user)
        db.session.add(prefs)
        db.session.commit()

    if request.method == "POST":
        selection = (request.form.get("wealth_profile") or "").strip().lower()
        if selection not in {"foundation", "operator"}:
            if request.form.get("skip"):
                selection = "foundation"
            else:
                flash("Pick one profile to continue.", "warning")
                return redirect(url_for("onboarding.profile_picker"))
        prefs.wealth_profile = selection
        db.session.add(prefs)
        db.session.commit()
        log_audit_event(
            "user.profile.updated",
            user=current_user,
            metadata={"wealth_profile": selection, "source": "onboarding"},
        )
        return redirect(url_for("dashboard"))

    current_value = (prefs.wealth_profile or "foundation").strip().lower()
    if current_value not in {"foundation", "operator"}:
        current_value = "foundation"

    return render_template("onboarding/profile.html", current_profile=current_value)
