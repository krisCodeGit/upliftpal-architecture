"""Wealth blueprint routes powered by Agentic AI for market intelligence."""

import json
from flask import render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from . import wealth_bp
from .services import (
    market_sentiment_snapshot,
    hedge_congress_activity,
    position_sizing_advice,
    price_levels_for_watchlist,
)
from app.ai import generate_trade_ideas, summarize_market_sentiment
from app import db
from app.models import Preference

DEFAULT_WATCHLIST = "NVDA,MSFT,AAPL,GOOGL,AMZN,SPY,QQQ,SPX"

def _normalize_watchlist(raw: str) -> list[str]:
    return [t.strip().upper() for t in raw.split(",") if t.strip()]

def _parse_trade_ideas(raw: str) -> list[dict]:
    if not raw:
        return []
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    if raw.startswith("[") or raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                data = [data]
            return data
        except Exception:
            return []
    cleaned = []
    for block in raw.split("###"):
        block = block.strip()
        if not block:
            continue
        lines = [line.strip("- ").replace("**", "") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        cleaned.append({"title": lines[0], "bullets": lines[1:]})
    return cleaned

@wealth_bp.route("/", methods=["GET", "POST"])
@login_required
def overview():
    prefs = current_user.preferences
    if request.method == "POST":
        watchlist_input = request.form.get("watchlist", "")
        capital_input = request.form.get("capital", "").strip()
        risk_input = request.form.get("risk_pct", "").strip()
        query_args = {}
        if capital_input:
            query_args["capital"] = capital_input
        if risk_input:
            query_args["risk_pct"] = risk_input
        if watchlist_input:
            tickers_form = _normalize_watchlist(watchlist_input)
            if tickers_form:
                if prefs is None:
                    prefs = Preference(user=current_user)
                prefs.wealth_focus = ",".join(tickers_form)
                db.session.add(prefs)
                db.session.commit()
                flash("Watchlist updated.", "success")
        return redirect(url_for("wealth.overview", **query_args))

    watchlist_raw = (prefs.wealth_focus if prefs and prefs.wealth_focus else DEFAULT_WATCHLIST)
    tickers = _normalize_watchlist(watchlist_raw)
    if not tickers:
        tickers = _normalize_watchlist(DEFAULT_WATCHLIST)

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

    sentiment = market_sentiment_snapshot(tickers[:12])
    ai_summary = summarize_market_sentiment(tickers[:12])
    if ai_summary and not ai_summary.startswith("[AI error"):
        sentiment["summary"] = ai_summary
    trackers = hedge_congress_activity()
    levels = price_levels_for_watchlist(tickers[:12])
    sizing_cards = [
        {
            "ticker": level["ticker"],
            "sizing": position_sizing_advice(
                capital=capital_value,
                support=level["support"],
                resistance=level["resistance"],
                risk_pct=risk_fraction,
            ),
        }
        for level in levels
    ]
    return render_template(
        "wealth/overview.html",
        tickers=tickers,
        idea_blocks=[],
        sentiment=sentiment,
        trackers=trackers,
        levels=levels,
        sizing_cards=sizing_cards,
        focus_label=", ".join(tickers[:12]),
        watchlist_value=",".join(tickers),
        capital_value=capital_value,
        risk_pct_value=risk_pct_value,
    )

@wealth_bp.route("/ai/ideas")
@login_required
def ai_ideas():
    prefs = current_user.preferences
    watchlist_raw = request.args.get("tickers") or (prefs.wealth_focus if prefs and prefs.wealth_focus else DEFAULT_WATCHLIST)
    tickers = _normalize_watchlist(watchlist_raw)
    if not tickers:
        tickers = _normalize_watchlist(DEFAULT_WATCHLIST)
    focus = tickers[:12]
    idea_text = generate_trade_ideas(focus)
    parsed = _parse_trade_ideas(idea_text)
    prepared = []
    by_ticker = { (block.get("ticker") or "").upper(): block for block in parsed }
    for symbol in focus:
        block = by_ticker.get(symbol.upper())
        if not block:
            block = {
                "ticker": symbol.upper(),
                "bias": "neutral",
                "levels": ["PH/PL TBD", "R1/S1 TBD", "VWAP TBD"],
                "momentum": "Awaiting fresh data",
                "risk": "Use current plan until AI refreshes"
            }
        prepared.append(block)
    return jsonify({"blocks": prepared, "raw": idea_text})
