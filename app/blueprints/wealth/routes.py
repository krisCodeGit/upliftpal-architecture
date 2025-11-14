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
from app.ai import generate_trade_ideas, summarize_market_sentiment, generate_zero_dte_setups
from app import db
from app.models import Preference


DEFAULT_WATCHLIST = "NVDA,TSLA,AMZN,META,MSFT,AAPL,GOOGL,SPX,SPY,QQQ"
DEFAULT_SWING_LIST = "SMCI,LLY,AVGO,XLE,XLF,AMD"
DEFAULT_LONG_LIST = "VTI,VOO,XLK,LLY,MSFT"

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
        form_id = request.form.get("form_id", "options")
        query_args = {}
        if form_id == "options":
            watchlist_input = request.form.get("watchlist", "")
            capital_input = request.form.get("capital", "").strip()
            risk_input = request.form.get("risk_pct", "").strip()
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
                    flash("Scalper watchlist updated.", "success")
        elif form_id == "swing":
            if request.form.get("use_ai") == "1":
                swing_input = request.form.get("ai_value", DEFAULT_SWING_LIST)
            else:
                swing_input = request.form.get("swing_watchlist", "")
            swing_form = _normalize_watchlist(swing_input)
            if swing_form:
                if prefs is None:
                    prefs = Preference(user=current_user)
                prefs.swing_watchlist = ",".join(swing_form)
                db.session.add(prefs)
                db.session.commit()
                flash("Swing watchlist saved.", "success")
        elif form_id == "long":
            if request.form.get("use_ai") == "1":
                long_input = request.form.get("ai_value", DEFAULT_LONG_LIST)
            else:
                long_input = request.form.get("long_watchlist", "")
            long_form = _normalize_watchlist(long_input)
            if long_form:
                if prefs is None:
                    prefs = Preference(user=current_user)
                prefs.long_watchlist = ",".join(long_form)
                db.session.add(prefs)
                db.session.commit()
                flash("Long-term watchlist saved.", "success")
        return redirect(url_for("wealth.overview", **query_args))

    watchlist_raw = (prefs.wealth_focus if prefs and prefs.wealth_focus else DEFAULT_WATCHLIST)
    tickers = _normalize_watchlist(watchlist_raw)
    if not tickers:
        tickers = _normalize_watchlist(DEFAULT_WATCHLIST)

    swing_raw = (prefs.swing_watchlist if prefs and prefs.swing_watchlist else DEFAULT_SWING_LIST)
    swing_list = _normalize_watchlist(swing_raw)
    if not swing_list:
        swing_list = _normalize_watchlist(DEFAULT_SWING_LIST)

    long_raw = (prefs.long_watchlist if prefs and prefs.long_watchlist else DEFAULT_LONG_LIST)
    long_list = _normalize_watchlist(long_raw)
    if not long_list:
        long_list = _normalize_watchlist(DEFAULT_LONG_LIST)

    ai_swing_defaults = _normalize_watchlist(DEFAULT_SWING_LIST)
    ai_long_defaults = _normalize_watchlist(DEFAULT_LONG_LIST)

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
    options_watchlist = tickers
    swing_watchlist = swing_list or ai_swing_defaults
    long_watchlist = long_list or ai_long_defaults

    options_levels = price_levels_for_watchlist(options_watchlist[:12])
    swing_levels = price_levels_for_watchlist(swing_watchlist[:10])
    long_levels = price_levels_for_watchlist(long_watchlist[:10])
    for level in options_levels:
        level.setdefault("high", level.get("resistance"))
        level.setdefault("low", level.get("support"))
        span = (level.get("support", 0) + level.get("resistance", 0)) / 2
        level.setdefault("vwap", round(span, 2))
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
        for level in swing_levels[:8]
    ]
    sentiment_entries = sentiment.get("entries", [])
    sentiment_map = {entry.get("ticker", "").upper(): entry for entry in sentiment_entries}

    # --- Kris added new: 0DTE setups + Pump/Dump via dedicated AI helper ---
    zero_dte_raw = None
    zero_dte_blocks = []
    try:
        zero_dte_raw = generate_zero_dte_setups(tickers[:6])
        parsed = json.loads(zero_dte_raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        zero_dte_blocks = parsed or []
    except Exception as exc:
        # If anything goes wrong, we just fall back to the old sentiment-only logic.
        print(f"[Wealth] zero_dte generation failed: {exc}")
        zero_dte_blocks = []

    zero_map = {(b.get("ticker") or "").upper(): b for b in zero_dte_blocks}

    #Kris added for A+ 0DTE setups and Pump/Dump tags
    def _build_options_setup(level):
        symbol = level.get("ticker", "?").upper()

        ai_block = zero_map.get(symbol, {}) or {}
        # Bias from dedicated 0DTE engine first, then sentiment, then neutral
        bias = (
            (ai_block.get("bias") or "") 
            or (sentiment_map.get(symbol, {}) or {}).get("bias", "neutral")
        )

        # Prefer AI-crafted plans if available
        call_plan = ai_block.get("a_plus_call") or \
            f"Above VWAP with stop {level.get('support')} and target {level.get('resistance')}"
        put_plan = ai_block.get("a_plus_put") or \
            f"Below VWAP risk {level.get('resistance')} / target {level.get('support')}"

        summary = ai_block.get("summary") or \
            (sentiment_map.get(symbol, {}) or {}).get("note", "Watching flows")

        return {
            "ticker": symbol,
            "bias": bias,
            "summary": summary,
            "call_plan": call_plan,
            "put_plan": put_plan,
        }
    
    def _pump_dump(level):
        symbol = level.get("ticker", "?").upper()
        ai_block = zero_map.get(symbol, {}) or {}
        tag = ai_block.get("pump_or_dump")
        reason = ai_block.get("reason")

        if not tag:
            # Fallback: derive from sentiment if AI didn't provide a tag
            bias = (sentiment_map.get(symbol, {}) or {}).get("bias", "neutral").lower()
            tag = "PUMP" if "bull" in bias else "DUMP" if "bear" in bias else "MIXED"
        if not reason:
            reason = (sentiment_map.get(symbol, {}) or {}).get("note", "Monitoring key levels")

        return {"ticker": symbol, "tag": tag, "reason": reason}

    options_setups = [_build_options_setup(level) for level in options_levels[:6]]
    pump_dump_signals = [_pump_dump(level) for level in options_levels[:6]]

    options_watchlist = options_watchlist or tickers
    swing_watchlist = swing_list
    long_watchlist = long_list

    swing_briefs = [
        {
            "ticker": level["ticker"],
            "entry": level.get("support"),
            "target": level.get("resistance"),
            "momentum": (sentiment_map.get(level["ticker"].upper(), {}) or {}).get("note", "Focus on range trading"),
        }
        for level in swing_levels[:4]
    ]

    long_term_outlook = [
        {
            "ticker": level["ticker"],
            "thesis": "Accumulating on macro tailwinds and steady EPS growth.",
            "rating": (sentiment_map.get(level["ticker"].upper(), {}) or {}).get("bias", "Hold"),
        }
        for level in long_levels[:4]
    ]

    return render_template(
        "wealth/overview.html",
        tickers=tickers,
        sentiment=sentiment,
        trackers=trackers,
        levels=options_levels,
        sizing_cards=sizing_cards,
        focus_label=", ".join(options_watchlist[:12]),
        watchlist_value=",".join(options_watchlist),
        capital_value=capital_value,
        risk_pct_value=risk_pct_value,
        options_watchlist=", ".join(options_watchlist[:10]),
        swing_watchlist=", ".join(swing_watchlist[:10]),
        long_watchlist=", ".join(long_watchlist[:10]),
        swing_watchlist_value=",".join(swing_watchlist),
        long_watchlist_value=",".join(long_watchlist),
        options_setups=options_setups,
        pump_dump_signals=pump_dump_signals,
        swing_briefs=swing_briefs,
        long_term_outlook=long_term_outlook,
        swing_ai_value=",".join(ai_swing_defaults),
        long_ai_value=",".join(ai_long_defaults),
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
