"""API endpoints for wealth desks."""

import os
from flask import Blueprint, jsonify, request, current_app
from flask_login import login_required, current_user
from app.ai import swings_desk_snapshot, investments_desk_snapshot
from .services import position_sizing_advice, price_levels_for_watchlist

wealth_api_bp = Blueprint("wealth_api", __name__)


def _ai_logging_enabled() -> bool:
    """True only for verbose levels (debug/info) — gates expensive log formatting."""
    value = os.getenv("APP_LOG_LEVEL", "").strip().lower()
    return value in {"debug", "info", "1", "true", "yes", "on"}


def _normalize_watchlist(raw: str) -> list[str]:
    return [t.strip().upper() for t in raw.split(",") if t.strip()]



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
    # Position sizing is based on the user's watchlist.
    sizing_tickers = watchlist[:8]
    sizing_rows: list[dict] = []
    if capital_value and risk_fraction and sizing_tickers:
        remaining_capital = capital_value
        levels = price_levels_for_watchlist(sizing_tickers)
        for level in levels:
            sizing = position_sizing_advice(
                capital=capital_value,
                support=level.get("support"),
                resistance=level.get("resistance"),
                risk_pct=risk_fraction,
            )
            entry_price = sizing.get("entry") or 0
            stop_price = sizing.get("stop") or 0
            if not entry_price or not stop_price:
                continue
            risk_per_share = round(abs(entry_price - stop_price), 2)
            position_size = int(sizing.get("position_size") or 0)
            if position_size <= 0:
                continue
            # Cap each position at 15% of total capital
            max_position_dollars = capital_value * 0.15
            max_shares_by_cap = int(max_position_dollars / entry_price) if entry_price > 0 else position_size
            position_size = min(position_size, max_shares_by_cap)
            if position_size <= 0:
                continue
            position_dollars = entry_price * position_size
            if remaining_capital <= 0:
                break
            if position_dollars > remaining_capital:
                position_size = int(remaining_capital / entry_price)
                position_dollars = entry_price * position_size
            if position_size <= 0:
                continue
            remaining_capital -= position_dollars
            max_loss = round(position_size * risk_per_share, 2)
            sizing_rows.append(
                {
                    "ticker": level.get("ticker"),
                    "entry_price": round(entry_price, 2),
                    "stop_price": round(stop_price, 2),
                    "risk_per_share": risk_per_share,
                    "recommended_shares": position_size,
                    "position_dollars": round(position_dollars, 2),
                    "max_loss": max_loss,
                }
            )
    payload = {
        "as_of_et": snapshot.get("as_of_et"),
        "sections": {
            "market_snapshot": {"enabled": True, **(snapshot.get("market_snapshot") or {})},
            "watchlist": {"enabled": bool(watchlist), "updates": watchlist_updates},
            "ai_suggestions": {"enabled": True, "items": []},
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
