"""Settings routes for profile updates."""

import logging
import os
import json
import time
from pathlib import Path
from datetime import datetime, timedelta

import stripe
from flask import render_template, request, redirect, url_for, flash, current_app, jsonify
from flask_login import login_required, current_user, logout_user

from app import db
from app.audit import log_audit_event
from app.ai import (
    clear_ai_cache,
    clear_market_pulse_cache,
    clear_market_pulse_headlines,
    daily_health_brief,
    daily_wealth_brief,
    generate_watchlist_suggestion,
    investments_desk_snapshot,
    options_desk_snapshot,
    preload_market_pulse_headlines,
    refresh_notable_disclosures,
    swings_desk_snapshot,
    watchlist_discovery_seed,
)
from app.models import AdminSetting, Preference, User, WearableConnection
from app.blueprints.health.services import (
    convert_weight_to_lbs,
    format_weight_value,
    normalize_weight_unit,
)
from . import settings_bp

logger = logging.getLogger("upliftpal.settings")


@settings_bp.route("/settings", methods=["GET"])
@login_required
def settings_home():
    prefs = current_user.preferences
    if prefs is None:
        prefs = Preference(user=current_user)
        db.session.add(prefs)
        db.session.commit()

    # Wealth profile
    current_value = (prefs.wealth_profile or "foundation").strip().lower()
    if current_value not in {"foundation", "operator"}:
        current_value = "foundation"

    # Health preferences
    health_goal = prefs.health_goal or "recomp"
    weight_unit = normalize_weight_unit(prefs.weight_unit if prefs else "lb")
    current_weight = format_weight_value(prefs.current_weight if prefs else None, weight_unit)
    target_weight = format_weight_value(prefs.target_weight if prefs else None, weight_unit)
    gender = prefs.gender or ""
    fitness_level = prefs.fitness_level or "intermediate"

    # Subscription status
    subscription = current_user.subscription
    is_premium = subscription and subscription.is_active()
    premium_status_label = None
    if is_premium and subscription.current_period_end:
        now = datetime.utcnow()
        seconds_left = max(0, (subscription.current_period_end - now).total_seconds())
        days_left = max(1, int(seconds_left // 86400 + (1 if seconds_left % 86400 else 0)))
        if subscription.stripe_sub_id:
            premium_status_label = f"Renews in {days_left} days"
        else:
            premium_status_label = f"{days_left} days left"
    has_active_subscription = bool(subscription and subscription.stripe_sub_id and subscription.is_active())

    admin_emails = current_app.config.get("ADMIN_EMAILS", []) or []
    is_admin = (current_user.email or "").lower() in {email.lower() for email in admin_emails}

    # Wearable connection (for settings UI)
    wearable_connection = WearableConnection.query.filter_by(
        user_id=current_user.id, provider="oura"
    ).first()

    default_swing_watchlist = _get_admin_setting("default_swing_watchlist", "SMCI,LLY,AVGO,XLE,XLF")
    default_long_watchlist = _get_admin_setting("default_long_watchlist", "VTI,VOO,XLK,LLY,MSFT")
    dashboard_visits = []
    dashboard_visits_meta = {"total": 0, "shown": 0}
    if is_admin:
        dashboard_visits, dashboard_visits_meta = _dashboard_activity_snapshot()

    return render_template(
        "settings.html",
        current_profile=current_value,
        health_goal=health_goal,
        current_weight=current_weight,
        target_weight=target_weight,
        weight_unit=weight_unit,
        gender=gender,
        fitness_level=fitness_level,
        is_premium=is_premium,
        premium_status_label=premium_status_label,
        premium_default_price_id=os.getenv("PREMIUM_PRICE_ID", ""),
        recurring_price_id=os.getenv("RECURRING_PRICE_ID", ""),
        has_active_subscription=has_active_subscription,
        is_admin=is_admin,
        default_swing_watchlist=default_swing_watchlist,
        default_long_watchlist=default_long_watchlist,
        dashboard_visits=dashboard_visits,
        dashboard_visits_meta=dashboard_visits_meta,
        wearable_connection=wearable_connection,
    )


def _is_admin() -> bool:
    admin_emails = current_app.config.get("ADMIN_EMAILS", []) or []
    admin_set = {email.lower() for email in admin_emails}
    return (current_user.email or "").lower() in admin_set


def _get_admin_setting(key: str, default: str = "") -> str:
    entry = AdminSetting.query.filter_by(key=key).first()
    if not entry:
        return default
    return (entry.value or "").strip() or default


def _set_admin_setting(key: str, value: str) -> None:
    entry = AdminSetting.query.filter_by(key=key).first()
    if not entry:
        entry = AdminSetting(key=key, value=value)
        db.session.add(entry)
    else:
        entry.value = value
    db.session.commit()


def _dashboard_activity_file_path() -> Path:
    logs_dir = Path(current_app.root_path).parent / "logs"
    logs_dir.mkdir(exist_ok=True)
    return logs_dir / "dashboard_activity.json"


def _read_dashboard_activity() -> dict:
    path = _dashboard_activity_file_path()
    if not path.exists():
        return {"users": {}}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {"users": {}}
    except Exception:
        return {"users": {}}


def _dashboard_activity_snapshot(limit: int = 20) -> tuple[list[dict], dict]:
    data = _read_dashboard_activity()
    users = data.get("users", {}) if isinstance(data, dict) else {}
    now = time.time()

    def _format_age(seconds: float) -> str:
        if seconds < 60:
            return "just now"
        minutes = int(seconds // 60)
        if minutes < 60:
            return f"{minutes}m ago"
        hours = minutes // 60
        return f"{hours}h ago"

    recent = []
    for entry in users.values():
        if not isinstance(entry, dict):
            continue
        last_seen = entry.get("last_seen")
        if not isinstance(last_seen, (int, float)):
            continue
        age_label = _format_age(now - last_seen)
        payload = {
            "name": entry.get("name") or "",
            "email": entry.get("email") or "",
            "last_seen": last_seen,
            "age": age_label,
        }
        recent.append(payload)
    recent.sort(key=lambda item: item["last_seen"], reverse=True)
    recent_meta = {"total": len(recent), "shown": min(len(recent), limit)}
    return recent[:limit], recent_meta


def _parse_watchlist(value: str) -> list[str]:
    return [t.strip().upper() for t in (value or "").split(",") if t.strip()]


def _default_swing_list() -> list[str]:
    stored = _get_admin_setting("default_swing_watchlist", "SMCI,LLY,AVGO,XLE,XLF")
    parsed = _parse_watchlist(stored)
    return parsed or ["SMCI", "LLY", "AVGO", "XLE", "XLF"]


def _default_long_list() -> list[str]:
    stored = _get_admin_setting("default_long_watchlist", "VTI,VOO,XLK,LLY,MSFT")
    parsed = _parse_watchlist(stored)
    return parsed or ["VTI", "VOO", "XLK", "LLY", "MSFT"]


def _market_pulse_targets(prefs) -> list[str]:
    default_focus = "NVDA,TSLA,MSFT,SPY,QQQ"
    targets = [""]
    wealth_focus = (prefs.wealth_focus or "").strip() if prefs else ""
    if wealth_focus:
        normalized_focus = ",".join([t.strip().upper() for t in wealth_focus.split(",") if t.strip()])
        normalized_default = ",".join([t.strip().upper() for t in default_focus.split(",") if t.strip()])
        if normalized_focus and normalized_focus != normalized_default:
            targets.append(normalized_focus)
    return list(dict.fromkeys(targets))


def _preload_dashboard_cache() -> dict:
    results = {"dashboard_wealth": 0, "dashboard_health": 0}
    prefs = current_user.preferences

    wealth_targets = _market_pulse_targets(prefs)

    default_health = ("recomp", "intermediate")
    current_health = (
        ((prefs.health_goal or "recomp").strip() if prefs and prefs.health_goal else "recomp"),
        ((prefs.fitness_level or "intermediate").strip() if prefs and prefs.fitness_level else "intermediate"),
    )
    health_targets = [default_health]
    if current_health != default_health:
        health_targets.append(current_health)

    for tickers in wealth_targets:
        daily_wealth_brief(
            "foundation",
            tickers,
            "admin_preload",
            force_refresh=True,
            preserve_cached_on_failure=True,
        )
        results["dashboard_wealth"] += 1
    for goal, level in dict.fromkeys(health_targets):
        daily_health_brief(
            goal,
            level,
            "admin_preload",
            force_refresh=True,
            preserve_cached_on_failure=True,
        )
        results["dashboard_health"] += 1
    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()
    return results


def _preload_wealth_cache() -> dict:
    results = {
        "options": 0,
        "swings": 0,
        "investments": 0,
        "watchlist": 0,
    }
    options_desk_snapshot(force=True, preserve_cached_on_failure=True)
    results["options"] += 1
    swings_desk_snapshot(
        force=True,
        watchlist=None,
        preserve_cached_on_failure=True,
    )
    results["swings"] += 1
    investments_desk_snapshot(
        force=True,
        watchlist=None,
        portfolio_capital=None,
        risk_appetite=None,
        wealth_profile="foundation",
        preserve_cached_on_failure=True,
    )
    results["investments"] += 1
    generate_watchlist_suggestion(
        "swing",
        watchlist_discovery_seed("swing"),
        with_rationale=True,
        force=True,
        preserve_cached_on_failure=True,
    )
    generate_watchlist_suggestion(
        "long",
        watchlist_discovery_seed("long"),
        with_rationale=True,
        force=True,
        preserve_cached_on_failure=True,
    )
    results["watchlist"] += 2
    return results


@settings_bp.route("/settings/admin/clear-market-pulse-headlines", methods=["POST"])
@login_required
def admin_clear_market_pulse_headlines():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    result = clear_market_pulse_headlines()
    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()
    flash(f"Market Pulse headlines cleared ({result['cleared']} entries). Watchlists preserved.", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/clear-market-pulse-cache", methods=["POST"])
@login_required
def admin_clear_market_pulse_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    result = clear_market_pulse_cache()
    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()
    flash(f"Full Market Pulse cache cleared ({result['cleared']} entries).", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/clear-ai-cache", methods=["POST"])
@login_required
def admin_clear_ai_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    counts = clear_ai_cache()
    total = sum(
        value for key, value in counts.items() if key.endswith("_cache") and isinstance(value, int)
    )
    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()
    flash(f"AI cache cleared ({total} entries).", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/clear-all-cache", methods=["POST"])
@login_required
def admin_clear_all_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    counts = clear_ai_cache()
    ai_total = sum(
        value for key, value in counts.items() if key.endswith("_cache") and isinstance(value, int)
    )
    response_cache = current_app.extensions.get("dashboard_response_cache")
    response_cleared = len(response_cache) if isinstance(response_cache, dict) else 0
    if isinstance(response_cache, dict):
        response_cache.clear()
    flash(f"All cache cleared (AI {ai_total}, dashboard {response_cleared}).", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/preload-market-pulse-cache", methods=["POST"])
@login_required
def admin_preload_market_pulse_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    prefs = current_user.preferences
    warmed_keys = 0
    logger.info("admin preload start kind=market_pulse_full user_id=%s", current_user.id)
    for tickers in _market_pulse_targets(prefs):
        daily_wealth_brief(
            "foundation",
            tickers,
            "admin_preload_pulse",
            force_refresh=True,
            preserve_cached_on_failure=True,
        )
        warmed_keys += 1

    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()

    flash(
        f"Full Market Pulse refresh attempted ({warmed_keys} key{'s' if warmed_keys != 1 else ''}); prior cache is preserved if fresh content fails checks.",
        "success",
    )
    logger.info("admin preload done kind=market_pulse_full user_id=%s warmed_keys=%s", current_user.id, warmed_keys)
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/preload-market-pulse-headlines", methods=["POST"])
@login_required
def admin_preload_market_pulse_headlines():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    prefs = current_user.preferences
    warmed_keys = 0
    logger.info("admin preload start kind=market_pulse_headlines user_id=%s", current_user.id)
    for tickers in _market_pulse_targets(prefs):
        preload_market_pulse_headlines("foundation", tickers, "admin_preload_pulse_headlines")
        warmed_keys += 1

    response_cache = current_app.extensions.get("dashboard_response_cache")
    if isinstance(response_cache, dict):
        response_cache.clear()

    flash(
        f"Market Pulse headlines refresh attempted ({warmed_keys} key{'s' if warmed_keys != 1 else ''}); watchlists were preserved.",
        "success",
    )
    logger.info("admin preload done kind=market_pulse_headlines user_id=%s warmed_keys=%s", current_user.id, warmed_keys)
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/preload-dashboard-cache", methods=["POST"])
@login_required
def admin_preload_dashboard_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    logger.info("admin preload start kind=dashboard user_id=%s", current_user.id)
    results = _preload_dashboard_cache()
    flash(
        f"Dashboard AI refresh attempted (wealth {results['dashboard_wealth']}, health {results['dashboard_health']}); prior cache is preserved if fresh content fails checks.",
        "success",
    )
    logger.info(
        "admin preload done kind=dashboard user_id=%s dashboard_wealth=%s dashboard_health=%s",
        current_user.id,
        results["dashboard_wealth"],
        results["dashboard_health"],
    )
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/preload-wealth-cache", methods=["POST"])
@login_required
def admin_preload_wealth_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    logger.info("admin preload start kind=wealth_common user_id=%s", current_user.id)
    results = _preload_wealth_cache()
    flash(
        "Common Wealth page AI refresh attempted (options {options}, swings {swings}, investments {investments}, watchlists {watchlist}); prior cache is preserved if fresh content is weak.".format(**results),
        "success",
    )
    logger.info(
        "admin preload done kind=wealth_common user_id=%s options=%s swings=%s investments=%s watchlist=%s",
        current_user.id,
        results["options"],
        results["swings"],
        results["investments"],
        results["watchlist"],
    )
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/preload-all-cache", methods=["POST"])
@login_required
def admin_preload_all_cache():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    logger.info("admin preload start kind=all user_id=%s", current_user.id)
    dash = _preload_dashboard_cache()
    wealth = _preload_wealth_cache()
    flash(
        "Dashboard + common Wealth AI refresh attempted — Dashboard (wealth {dw}, health {dh}), Wealth page (options {opt}, swings {sw}, investments {inv}, watchlists {wl}). Existing cache is preserved when a refresh comes back weak.".format(
            dw=dash["dashboard_wealth"],
            dh=dash["dashboard_health"],
            opt=wealth["options"],
            sw=wealth["swings"],
            inv=wealth["investments"],
            wl=wealth["watchlist"],
        ),
        "success",
    )
    logger.info(
        "admin preload done kind=all user_id=%s dashboard_wealth=%s dashboard_health=%s options=%s swings=%s investments=%s watchlist=%s",
        current_user.id,
        dash["dashboard_wealth"],
        dash["dashboard_health"],
        wealth["options"],
        wealth["swings"],
        wealth["investments"],
        wealth["watchlist"],
    )
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/watchlist-defaults/save", methods=["POST"])
@login_required
def admin_save_watchlist_defaults():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    swing_value = (request.form.get("default_swing_watchlist") or "").strip()
    long_value = (request.form.get("default_long_watchlist") or "").strip()
    _set_admin_setting("default_swing_watchlist", swing_value)
    _set_admin_setting("default_long_watchlist", long_value)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True})
    flash("Example watchlists saved.", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/watchlist-defaults/generate", methods=["POST"])
@login_required
def admin_generate_watchlist_defaults():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    base_swing = watchlist_discovery_seed("swing")
    base_long = watchlist_discovery_seed("long")
    swing_payload = generate_watchlist_suggestion("swing", base_swing, with_rationale=True, force=True)
    long_payload = generate_watchlist_suggestion("long", base_long, with_rationale=True, force=True)
    swing_tickers = swing_payload.get("tickers") if isinstance(swing_payload, dict) else []
    long_tickers = long_payload.get("tickers") if isinstance(long_payload, dict) else []
    if swing_tickers:
        _set_admin_setting("default_swing_watchlist", ",".join(swing_tickers))
    if long_tickers:
        _set_admin_setting("default_long_watchlist", ",".join(long_tickers))
    flash("Pal has updated the example watchlists with the most recent analysis.", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/admin/refresh-disclosures", methods=["POST"])
@login_required
def admin_refresh_disclosures():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("settings.settings_home"))
    disclosures = refresh_notable_disclosures(limit=5)
    if not disclosures or not disclosures.get("items"):
        flash("Unable to refresh disclosures. Keeping existing list.", "warning")
        return redirect(url_for("settings.settings_home") + "#admin")
    _set_admin_setting("foundation_disclosures", json.dumps(disclosures))
    flash("Notable disclosures refreshed with the latest analysis.", "success")
    return redirect(url_for("settings.settings_home") + "#admin")


@settings_bp.route("/settings/profile", methods=["POST"])
@login_required
def update_profile():
    username = (request.form.get("username") or "").strip()

    if not username:
        flash("Username is required.", "warning")
        return redirect(url_for("settings.settings_home"))

    # Check if username is taken by another user
    if username != current_user.username:
        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            flash("Username already taken.", "warning")
            return redirect(url_for("settings.settings_home"))

    # Update user profile
    current_user.username = username
    db.session.commit()

    log_audit_event(
        "user.profile.updated",
        user=current_user,
        metadata={"username": username, "source": "settings"},
    )
    flash("Profile updated.", "success")
    return redirect(url_for("settings.settings_home"))


@settings_bp.route("/settings/password", methods=["POST"])
@login_required
def change_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not current_password or not new_password or not confirm_password:
        flash("All password fields are required.", "warning")
        return redirect(url_for("settings.settings_home"))

    if not current_user.check_password(current_password):
        flash("Current password is incorrect.", "warning")
        return redirect(url_for("settings.settings_home"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "warning")
        return redirect(url_for("settings.settings_home"))

    if len(new_password) < 8:
        flash("Password must be at least 8 characters.", "warning")
        return redirect(url_for("settings.settings_home"))

    current_user.set_password(new_password)
    db.session.commit()

    log_audit_event(
        "user.password.changed",
        user=current_user,
        metadata={"source": "settings"},
    )
    flash("Password changed successfully.", "success")
    return redirect(url_for("settings.settings_home"))


@settings_bp.route("/settings/close-account", methods=["POST"])
@login_required
def close_account():
    subscription = current_user.subscription
    confirm = (request.form.get("confirm") or "").strip()
    if confirm != "1":
        flash("Please confirm before closing your account.", "warning")
        return redirect(url_for("settings.settings_home") + "#close-account")
    if subscription and subscription.stripe_sub_id and subscription.is_active():
        stripe.api_key = current_app.config.get("STRIPE_SECRET_KEY") or os.getenv("STRIPE_SECRET_KEY", "")
        if not stripe.api_key:
            flash("Stripe is not configured right now. Please contact support to close your account safely.", "warning")
            return redirect(url_for("settings.settings_home") + "#close-account")
        try:
            stripe.Subscription.cancel(
                subscription.stripe_sub_id,
                prorate=False,
                invoice_now=False,
            )
        except Exception as exc:
            current_app.logger.error(
                "Stripe subscription cancel failed user_id=%s subscription=%s error=%s",
                current_user.id,
                subscription.stripe_sub_id,
                exc,
            )
            flash("We could not cancel recurring billing right now. Please try again in a moment.", "warning")
            return redirect(url_for("settings.settings_home") + "#close-account")
        subscription.is_premium = False
        subscription.current_period_end = datetime.utcnow()
    now = datetime.utcnow()
    current_user.is_deactivated = True
    current_user.deactivated_at = now
    current_user.delete_after = now + timedelta(days=30)
    db.session.commit()
    log_audit_event(
        "user.account.closed",
        user=current_user,
        metadata={"delete_after": current_user.delete_after.isoformat()},
    )
    logout_user()
    flash("Account closed. You can reactivate by logging in within 30 days.", "success")
    return redirect(url_for("index"))


@settings_bp.route("/settings/wealth-profile", methods=["POST"])
@login_required
def update_wealth_profile():
    selection = (request.form.get("wealth_profile") or "").strip().lower()
    if selection not in {"foundation", "operator"}:
        flash("Pick a valid profile option.", "warning")
        return redirect(url_for("settings.settings_home"))

    prefs = current_user.preferences
    if prefs is None:
        prefs = Preference(user=current_user)
    prefs.wealth_profile = selection
    db.session.add(prefs)
    db.session.commit()
    log_audit_event(
        "user.profile.updated",
        user=current_user,
        metadata={"wealth_profile": selection, "source": "settings"},
    )
    flash("Wealth profile updated.", "success")
    return redirect(url_for("settings.settings_home"))


@settings_bp.route("/settings/health-preferences", methods=["POST"])
@login_required
def update_health_preferences():
    health_goal = (request.form.get("health_goal") or "recomp").strip().lower()
    current_weight_raw = (request.form.get("current_weight") or "").strip()
    target_weight_raw = request.form.get("target_weight", "")
    gender = (request.form.get("gender") or "").strip().lower()
    fitness_level = (request.form.get("fitness_level") or "intermediate").strip().lower()
    weight_unit = normalize_weight_unit(request.form.get("weight_unit") or "lb")

    # Validate health goal
    if health_goal not in {"cut", "recomp", "bulk"}:
        flash("Invalid health goal.", "warning")
        return redirect(url_for("settings.settings_home"))

    current_weight = None
    if current_weight_raw:
        try:
            current_weight_value = float(current_weight_raw)
            if current_weight_value <= 0:
                raise ValueError("Weight must be positive")
            current_weight = convert_weight_to_lbs(current_weight_value, weight_unit)
        except (ValueError, TypeError):
            flash("Invalid current weight.", "warning")
            return redirect(url_for("settings.settings_home"))

    target_weight = None
    if target_weight_raw:
        try:
            target_weight_value = float(target_weight_raw)
            if target_weight_value <= 0:
                raise ValueError("Weight must be positive")
            target_weight = convert_weight_to_lbs(target_weight_value, weight_unit)
        except (ValueError, TypeError):
            flash("Invalid target weight.", "warning")
            return redirect(url_for("settings.settings_home"))

    # Validate fitness level
    if fitness_level not in {"beginner", "intermediate", "advanced"}:
        flash("Invalid activity level.", "warning")
        return redirect(url_for("settings.settings_home"))

    # Update preferences
    prefs = current_user.preferences
    if prefs is None:
        prefs = Preference(user=current_user)

    prefs.health_goal = health_goal
    prefs.current_weight = current_weight
    prefs.target_weight = target_weight
    prefs.weight_unit = weight_unit
    prefs.gender = gender
    prefs.fitness_level = fitness_level

    db.session.add(prefs)
    db.session.commit()

    log_audit_event(
        "user.health.updated",
        user=current_user,
        metadata={
            "health_goal": health_goal,
            "current_weight": current_weight,
            "target_weight": target_weight,
            "weight_unit": weight_unit,
            "gender": gender,
            "fitness_level": fitness_level,
            "source": "settings",
        },
    )
    flash("Health preferences updated.", "success")
    return redirect(url_for("settings.settings_home"))
