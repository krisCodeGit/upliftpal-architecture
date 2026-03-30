"""Wearables blueprint — Oura OAuth2 flow, API endpoints, preference toggles."""

import os
import secrets
import logging
from datetime import datetime, date, timedelta

from flask import (
    Blueprint, current_app, flash, jsonify, redirect,
    request, session, url_for,
)
from flask_login import current_user, login_required

from app import db
from app.models import WearableConnection, VitalitySignal, Preference
from app.wearables.encryption import encrypt_token
from app.wearables.oura import build_auth_url, exchange_code, fetch_daily_data
from app.wearables.vitality import compute_vitality_signal, get_today_edge
from app.audit import log_audit_event

logger = logging.getLogger(__name__)

wearables_bp = Blueprint("wearables", __name__)


# ── OAuth2 Flow ──────────────────────────────────────────────────────────

@wearables_bp.route("/oura/connect")
@login_required
def oura_connect():
    """Initiate Oura OAuth2 authorization flow."""
    state_token = secrets.token_urlsafe(32)
    session["oura_oauth_state"] = state_token
    auth_url = build_auth_url(state_token)
    return redirect(auth_url)


@wearables_bp.route("/oura/callback")
@login_required
def oura_callback():
    """Handle Oura OAuth2 callback — exchange code, store tokens, initial sync."""
    error = request.args.get("error")
    if error:
        logger.warning("Oura OAuth error: %s", error)
        flash("Oura connection was cancelled or denied.", "warning")
        return redirect(url_for("settings.settings_home") + "#wearables")

    code = request.args.get("code", "")
    state = request.args.get("state", "")
    expected_state = session.pop("oura_oauth_state", "")

    if not code or state != expected_state:
        flash("Invalid OAuth callback. Please try again.", "warning")
        return redirect(url_for("settings.settings_home") + "#wearables")

    # Exchange code for tokens
    try:
        tokens = exchange_code(code)
    except Exception as exc:
        logger.error("Oura token exchange failed: %s", exc)
        flash("Failed to connect to Oura. Please try again.", "warning")
        return redirect(url_for("settings.settings_home") + "#wearables")

    # Store connection (upsert — reactivate if previously disconnected)
    conn = WearableConnection.query.filter_by(
        user_id=current_user.id, provider="oura"
    ).first()

    if conn is None:
        conn = WearableConnection(user_id=current_user.id, provider="oura")

    conn.access_token = encrypt_token(tokens["access_token"])
    conn.refresh_token = encrypt_token(tokens["refresh_token"])
    conn.token_expires_at = datetime.utcnow() + timedelta(
        seconds=tokens.get("expires_in", 86400)
    )
    conn.connected_at = datetime.utcnow()
    conn.is_active = True
    db.session.add(conn)
    db.session.commit()

    # Initial sync — last 7 days (background-safe, but run inline for first connect)
    _initial_sync(conn)

    log_audit_event(
        "wearable.connected",
        user=current_user,
        metadata={"provider": "oura"},
    )

    # Bust edge cache so fresh data is picked up immediately
    session.pop("_edge_cached", None)

    flash("Oura Ring connected! Your Edge is now active.", "success")
    return redirect(url_for("settings.settings_home") + "#wearables")


@wearables_bp.route("/oura/disconnect", methods=["POST"])
@login_required
def oura_disconnect():
    """Disconnect Oura — revoke tokens, delete all wearable data."""
    conn = WearableConnection.query.filter_by(
        user_id=current_user.id, provider="oura"
    ).first()

    if conn:
        conn.is_active = False
        conn.access_token = ""
        conn.refresh_token = ""
        db.session.commit()

    # Delete all vitality signals for this user
    VitalitySignal.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()

    log_audit_event(
        "wearable.disconnected",
        user=current_user,
        metadata={"provider": "oura"},
    )

    # Bust edge cache
    session.pop("_edge_cached", None)

    flash("Oura Ring disconnected. All wearable data has been removed.", "success")
    return redirect(url_for("settings.settings_home") + "#wearables")


# ── Preference Toggles ──────────────────────────────────────────────────

@wearables_bp.route("/preferences", methods=["POST"])
@login_required
def update_wearable_preferences():
    """Toggle wearable nudges and morning declaration settings."""
    prefs = current_user.preferences
    if prefs is None:
        prefs = Preference(user=current_user)

    # Checkboxes: present = True, absent = False
    prefs.wearable_nudges_enabled = "wearable_nudges_enabled" in request.form
    prefs.morning_declaration_enabled = "morning_declaration_enabled" in request.form

    db.session.add(prefs)
    db.session.commit()

    flash("Wearable preferences updated.", "success")
    return redirect(url_for("settings.settings_home") + "#wearables")


# ── API Endpoints ────────────────────────────────────────────────────────

@wearables_bp.route("/api/edge")
@login_required
def api_edge():
    """Return today's Your Edge state + declaration (JSON)."""
    edge = get_today_edge(current_user)
    if edge is None:
        return jsonify({"connected": False}), 200
    edge["connected"] = True
    return jsonify(edge), 200


@wearables_bp.route("/api/vitality/history")
@login_required
def api_vitality_history():
    """Return vitality signal history (JSON)."""
    days = min(int(request.args.get("days", "7")), 90)
    start_date = date.today() - timedelta(days=days)

    signals = (
        VitalitySignal.query
        .filter_by(user_id=current_user.id)
        .filter(VitalitySignal.date >= start_date)
        .order_by(VitalitySignal.date.desc())
        .all()
    )

    return jsonify({
        "days": days,
        "signals": [
            {
                "date": s.date.isoformat(),
                "vitality_score": s.vitality_score,
                "tier": s.vitality_tier,
                "edge_state": s.edge_state,
                "readiness": s.readiness_score,
                "sleep": s.sleep_score,
                "hrv_balance": s.hrv_balance,
            }
            for s in signals
        ],
    }), 200


# ── Internal Helpers ─────────────────────────────────────────────────────

def _initial_sync(connection):
    """Pull last 7 days of Oura data after first connect."""
    try:
        today = date.today()
        start = (today - timedelta(days=7)).isoformat()
        end = today.isoformat()

        daily_data = fetch_daily_data(connection, start, end)

        for day in daily_data:
            day_date = date.fromisoformat(day["date"])
            score, tier, edge_state = compute_vitality_signal(
                readiness=day.get("readiness_score") or 0,
                sleep=day.get("sleep_score") or 0,
                hrv_balance=day.get("hrv_balance") or 0,
                stress_high_pct=day.get("stress_pct") or 0,
            )

            # Upsert
            signal = VitalitySignal.query.filter_by(
                user_id=connection.user_id, date=day_date
            ).first()
            if signal is None:
                signal = VitalitySignal(user_id=connection.user_id, date=day_date)

            signal.readiness_score = day.get("readiness_score")
            signal.sleep_score = day.get("sleep_score")
            signal.hrv_balance = day.get("hrv_balance")
            signal.resting_hr = day.get("resting_hr")
            signal.stress_pct = day.get("stress_pct")
            signal.vitality_score = score
            signal.vitality_tier = tier
            signal.edge_state = edge_state
            signal.source_provider = "oura"
            signal.created_at = datetime.utcnow()
            db.session.add(signal)

        connection.last_sync_at = datetime.utcnow()
        db.session.commit()
        logger.info(
            "Initial sync complete for user %s: %d days",
            connection.user_id, len(daily_data),
        )
    except Exception as exc:
        logger.error("Initial sync failed: %s", exc)
