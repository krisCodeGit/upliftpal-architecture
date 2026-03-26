"""API endpoints for wealth desks."""

import os
import re
from typing import Optional
from flask import Blueprint, jsonify, request, current_app
from flask_login import login_required, current_user
from app.ai import swings_desk_snapshot, investments_desk_snapshot

wealth_api_bp = Blueprint("wealth_api", __name__)


def _ai_logging_enabled() -> bool:
    """True only for verbose levels (debug/info) — gates expensive log formatting."""
    value = os.getenv("APP_LOG_LEVEL", "").strip().lower()
    return value in {"debug", "info", "1", "true", "yes", "on"}


def _normalize_watchlist(raw: str) -> list[str]:
    return [t.strip().upper() for t in raw.split(",") if t.strip()]


def _extract_numbers(text: str) -> list[float]:
    if not text:
        return []
    values = re.findall(r"\d+(?:\.\d+)?", str(text))
    nums = []
    for value in values:
        try:
            nums.append(float(value))
        except ValueError:
            continue
    return nums


def _capital_and_risk_from_request():
    capital = request.args.get("capital", "").strip()
    risk_arg = request.args.get("risk_pct", "").strip()
    try:
        capital_value = float(capital) if capital else 25000.0
    except ValueError:
        capital_value = 25000.0
    try:
        risk_pct_value = float(risk_arg) if risk_arg else 2.0
    except ValueError:
        risk_pct_value = 2.0
    risk_fraction = risk_pct_value / 100.0
    return capital_value, risk_pct_value, risk_fraction


def _swing_sizing_rows(items: list[dict], capital_value: Optional[float], risk_fraction: Optional[float]) -> list[dict]:
    if not capital_value or not risk_fraction:
        return []
    risk_dollars = capital_value * risk_fraction
    max_position_pct = 0.15
    rows = []
    for item in items:
        entry_nums = _extract_numbers(item.get("entry_zone", ""))
        stop_nums = _extract_numbers(item.get("stop", ""))
        if not entry_nums or not stop_nums:
            continue
        entry_price = entry_nums[0] if len(entry_nums) == 1 else sum(entry_nums[:2]) / 2
        stop_price = stop_nums[0]
        direction = (item.get("direction") or "").upper()
        risk_per_share = entry_price - stop_price if direction == "LONG" else stop_price - entry_price
        if risk_per_share <= 0:
            continue
        shares_by_risk = int(risk_dollars / risk_per_share)
        if shares_by_risk <= 0:
            continue
        max_position_dollars = capital_value * max_position_pct
        shares_by_max = int(max_position_dollars / entry_price) if entry_price > 0 else shares_by_risk
        recommended_shares = min(shares_by_risk, shares_by_max)
        if recommended_shares <= 0:
            continue
        position_dollars = recommended_shares * entry_price
        max_loss = recommended_shares * risk_per_share
        rows.append(
            {
                "ticker": item.get("ticker"),
                "entry": round(entry_price, 2),
                "stop": round(stop_price, 2),
                "risk_per_share": round(risk_per_share, 2),
                "shares": recommended_shares,
                "position_dollars": round(position_dollars, 2),
                "max_loss": round(max_loss, 2),
            }
        )
    return rows


@wealth_api_bp.route("/wealth/swings/overview", methods=["GET"])
@login_required
def swings_overview_api():
    prefs = current_user.preferences
    watchlist_raw = prefs.swing_watchlist if prefs and prefs.swing_watchlist else ""
    watchlist = _normalize_watchlist(watchlist_raw)
    force = request.args.get("force") == "1"
    capital_value = prefs.swing_capital if prefs else None
    risk_level = (prefs.swing_risk_level or "") if prefs else ""
    risk_fraction = None
    if risk_level:
        if risk_level.strip().lower() == "low":
            risk_fraction = 0.005
        elif risk_level.strip().lower() == "medium":
            risk_fraction = 0.01
        elif risk_level.strip().lower() == "high":
            risk_fraction = 0.02
    snapshot = swings_desk_snapshot(force=force, watchlist=watchlist)
    watchlist_updates = snapshot.get("watchlist_updates") or []
    suggestions = snapshot.get("ai_suggestions") or []
    sizing_rows = _swing_sizing_rows(suggestions, capital_value, risk_fraction)
    payload = {
        "as_of_et": snapshot.get("as_of_et"),
        "sections": {
            "market_snapshot": {"enabled": True, **(snapshot.get("market_snapshot") or {})},
            "watchlist": {"enabled": bool(watchlist), "updates": watchlist_updates},
            "ai_suggestions": {"enabled": True, "items": suggestions},
            "sizing": {"enabled": bool(sizing_rows), "rows": sizing_rows},
        },
    }
    if _ai_logging_enabled():
        current_app.logger.info(
            "swings api watchlist=%s updates=%s suggestions=%s sizing=%s",
            len(watchlist),
            len(watchlist_updates),
            len(suggestions),
            len(sizing_rows),
        )
    return jsonify(payload)


@wealth_api_bp.route("/wealth/investments/overview", methods=["GET"])
@login_required
def investments_overview_api():
    prefs = current_user.preferences
    holdings_raw = prefs.long_watchlist if prefs and prefs.long_watchlist else ""
    holdings = _normalize_watchlist(holdings_raw)
    force = request.args.get("force") == "1"
    snapshot = investments_desk_snapshot(
        force=force,
        watchlist=holdings,
        portfolio_capital=prefs.portfolio_capital if prefs else None,
        risk_appetite=(prefs.risk_appetite if prefs else None),
        wealth_profile=(prefs.wealth_profile if prefs else None),
    )
    holdings_items = snapshot.get("holdings") or []
    payload = {
        "as_of_et": snapshot.get("as_of_et"),
        "sections": {
            "market_snapshot": {"enabled": True, **(snapshot.get("market_snapshot") or {})},
            "holdings": {"enabled": bool(holdings), "items": holdings_items},
            "allocation": {"enabled": True, **(snapshot.get("allocation") or {})},
            "notable_disclosures": snapshot.get("notable_disclosures") or {"enabled": False},
        },
    }
    if _ai_logging_enabled():
        current_app.logger.info(
            "investments api holdings=%s items=%s",
            len(holdings),
            len(holdings_items),
        )
    return jsonify(payload)
