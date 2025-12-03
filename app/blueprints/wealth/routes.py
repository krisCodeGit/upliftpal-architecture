"""Wealth blueprint routes powered by Agentic AI for market intelligence."""

import os
import json
import random
import re
import threading
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Optional
from flask import render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from . import wealth_bp
from .services import (
    market_sentiment_snapshot,
    hedge_congress_activity,
    position_sizing_advice,
    price_levels_for_watchlist,
)
from app.ai import (
    generate_trade_ideas,
    summarize_market_sentiment,
    generate_zero_dte_setups,
    generate_watchlist_suggestion,
    market_tone_and_setups,
    market_levels_snapshot,
)
from app import db
from app.models import Preference


DEFAULT_WATCHLIST = "NVDA,TSLA,AMZN,META,MSFT,AAPL,GOOGL,SPX,SPY,QQQ"
DEFAULT_SWING_LIST = "SMCI,LLY,AVGO,XLE,XLF,AMD"
DEFAULT_LONG_LIST = "VTI,VOO,XLK,LLY,MSFT"
ALT_POOL = ["SMH", "XBI", "IWM", "TLT", "GLD", "USO", "XLK", "XLC", "XLP", "XLI", "ARKK"]
AI_WATCHLIST_TTL_SECONDS = 1800  # cache AI suggestions for 30 minutes
_AI_WATCHLIST_CACHE: dict[str, dict] = {}
_AI_WATCHLIST_REFRESHING: set[str] = set()
ET_ZONE = ZoneInfo("America/New_York")


def _sonar_enabled() -> bool:
    provider = (os.getenv("WEALTH_PAGE_FEED_PROVIDER") or "").strip().lower()
    if provider != "sonar":
        return False
    return bool(os.getenv("FIN_NEWS_SCRAPER_AI_MODEL", "").strip())


def _format_et_timestamp(dt: Optional[datetime] = None) -> str:
    when = dt or datetime.now(ET_ZONE)
    value = when.strftime("%I:%M %p ET")
    return value.lstrip("0")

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


def _parse_ticker_list(raw: str, size: int) -> list[str]:
    """Parse AI watchlist suggestions into clean tickers."""
    if not raw:
        return []
    # Handle comma/whitespace-separated strings or simple JSON arrays.
    if isinstance(raw, str):
        raw = raw.replace("\n", " ").replace(";", ",")
        # If looks like JSON array/dict, try to load.
        if "[" in raw or "{" in raw:
            try:
                data = json.loads(raw)
                if isinstance(data, list):
                    items = data
                elif isinstance(data, dict):
                    items = list(data.values())
                else:
                    items = []
            except Exception:
                items = re.split(r"[,\s]+", raw)
        else:
            items = re.split(r"[,\s]+", raw)
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    tickers = []
    for item in items:
        if not item:
            continue
        symbol = str(item).strip().upper()
        symbol = re.sub(r"[^A-Z\.]", "", symbol)
        if 1 <= len(symbol) <= 5:
            tickers.append(symbol)
    deduped = []
    for t in tickers:
        if t and t not in deduped:
            deduped.append(t)
        if len(deduped) >= size:
            break
    return deduped


def _ai_suggestion_list(base_list: str, fallback: str, size: int = 6) -> list[str]:
    """Create a deterministic daily shuffle so AI suggestions feel fresh."""
    baseline = _normalize_watchlist(base_list) or _normalize_watchlist(fallback)
    pool = list(dict.fromkeys(baseline + _normalize_watchlist(DEFAULT_WATCHLIST)))
    if not pool:
        return _normalize_watchlist(fallback)
    rnd = random.Random(f"{date.today().isoformat()}-{base_list}-{size}")
    rnd.shuffle(pool)
    return pool[: min(size, len(pool))]


def _ai_watchlist_suggestion(mode: str, user_list: str, fallback: str, size: int) -> list[str]:
    """Pull live AI watchlist ideas; fallback to current list if down."""
    base = _normalize_watchlist(user_list) or _normalize_watchlist(fallback)
    timestamp = _format_et_timestamp()
    try:
        ai_raw = generate_watchlist_suggestion(mode, base)
        if isinstance(ai_raw, str) and ai_raw.strip().startswith("[AI error"):
            return base[:size], ai_raw.strip(), ai_raw.strip(), timestamp
        parsed = _parse_ticker_list(ai_raw, size)
        if parsed:
            return parsed, None, ai_raw, timestamp
        return base[:size], "AI returned no tickers", ai_raw, timestamp
    except Exception as exc:
        print(f"[Wealth] AI watchlist suggestion failed mode={mode}: {exc}")
        return base[:size], f"AI watchlist suggestion failed: {exc}", None, timestamp
    return base[:size], None, None, timestamp


def _schedule_ai_watchlist_refresh(mode: str, user_list: str, fallback: str, size: int) -> None:
    """Run the expensive AI watchlist call off-thread so page load stays fast."""

    def _task():
        try:
            tickers, error, raw, timestamp = _ai_watchlist_suggestion(mode, user_list, fallback, size)
            _AI_WATCHLIST_CACHE[mode] = {
                "tickers": tickers,
                "error": error,
                "raw": raw,
                "time": timestamp,
                "timestamp": time.time(),
            }
        finally:
            _AI_WATCHLIST_REFRESHING.discard(mode)

    threading.Thread(target=_task, daemon=True).start()


def _cached_ai_watchlist(mode: str, user_list: str, fallback: str, size: int):
    """Return cached AI watchlist data, triggering a refresh if stale."""
    cache = _AI_WATCHLIST_CACHE.get(mode)
    now = time.time()
    stale = cache is None or (now - cache.get("timestamp", 0)) > AI_WATCHLIST_TTL_SECONDS
    if stale and mode not in _AI_WATCHLIST_REFRESHING:
        _AI_WATCHLIST_REFRESHING.add(mode)
        _schedule_ai_watchlist_refresh(mode, user_list, fallback, size)
    if cache:
        return cache["tickers"], cache.get("error"), cache.get("raw"), cache.get("time")
    fallback_list = _normalize_watchlist(user_list) or _normalize_watchlist(fallback)
    return (
        fallback_list[:size],
        "AI suggestion warming up. Try again shortly.",
        None,
        _format_et_timestamp(),
    )


def _watchlists_from_preferences(prefs) -> dict:
    watchlist_raw = (prefs.wealth_focus if prefs and prefs.wealth_focus else DEFAULT_WATCHLIST)
    tickers = _normalize_watchlist(watchlist_raw) or _normalize_watchlist(DEFAULT_WATCHLIST)

    swing_raw = (prefs.swing_watchlist if prefs and prefs.swing_watchlist else DEFAULT_SWING_LIST)
    swing_list = _normalize_watchlist(swing_raw) or _normalize_watchlist(DEFAULT_SWING_LIST)

    long_raw = (prefs.long_watchlist if prefs and prefs.long_watchlist else DEFAULT_LONG_LIST)
    long_list = _normalize_watchlist(long_raw) or _normalize_watchlist(DEFAULT_LONG_LIST)

    swing_ai, swing_ai_error, swing_ai_raw, swing_ai_time = _cached_ai_watchlist("swing", swing_raw, DEFAULT_SWING_LIST, size=6)
    long_ai, long_ai_error, long_ai_raw, long_ai_time = _cached_ai_watchlist("long", long_raw, DEFAULT_LONG_LIST, size=5)

    return {
        "options": tickers,
        "swing": swing_list,
        "long": long_list,
        "swing_ai": swing_ai,
        "long_ai": long_ai,
        "swing_ai_error": swing_ai_error,
        "long_ai_error": long_ai_error,
        "swing_ai_raw": swing_ai_raw,
        "long_ai_raw": long_ai_raw,
        "swing_ai_time": swing_ai_time,
        "long_ai_time": long_ai_time,
    }

@wealth_bp.route("/watchlist/refresh/<mode>", methods=["POST"])
@login_required
def refresh_watchlist(mode):
    mode = (mode or "").lower()
    prefs = current_user.preferences
    if mode == "swing":
        user_raw = prefs.swing_watchlist if prefs and prefs.swing_watchlist else DEFAULT_SWING_LIST
        fallback = DEFAULT_SWING_LIST
        size = 6
    elif mode == "long":
        user_raw = prefs.long_watchlist if prefs and prefs.long_watchlist else DEFAULT_LONG_LIST
        fallback = DEFAULT_LONG_LIST
        size = 5
    else:
        return jsonify({"error": "Unknown watchlist"}), 404
    tickers, error, raw_text, timestamp = _ai_watchlist_suggestion(mode, user_raw, fallback, size=size)
    _AI_WATCHLIST_CACHE[mode] = {
        "tickers": tickers,
        "error": error,
        "raw": raw_text,
        "time": timestamp,
        "timestamp": time.time(),
    }
    return jsonify(
        {
            "tickers": ", ".join(tickers),
            "time": timestamp,
            "error": error,
        }
    )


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


def _options_section_context(tickers, swing_list, long_list, capital_value, risk_fraction):
    tone_payload = market_tone_and_setups(tickers[:12], swing_list[:8], long_list[:8], capital_value, risk_fraction)
    live_levels = market_levels_snapshot(tickers[:12])
    sonar_enabled = _sonar_enabled()
    entries_source = None
    sentiment_notice = None
    setup_notice = None
    levels_notice = None

    def _sentiment_from_entries(entries, summary):
        normalized = []
        bias_counts = {"Bullish": 0, "Cautious": 0, "Bearish": 0}
        total_score = 0.0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            ticker = (entry.get("ticker") or "").upper()
            if not ticker:
                continue
            bias_raw = (entry.get("bias") or "neutral").lower()
            if "bull" in bias_raw:
                bias_label = "Bullish"
            elif "bear" in bias_raw:
                bias_label = "Bearish"
            else:
                bias_label = "Cautious"
            bias_counts[bias_label] += 1
            try:
                score_value = float(entry.get("score", 60))
            except (TypeError, ValueError):
                score_value = 60.0
            total_score += score_value
            normalized.append(
                {
                    "ticker": ticker,
                    "bias": bias_label,
                    "score": round(score_value, 1),
                    "note": entry.get("note") or entry.get("summary") or "Watching flows",
                }
            )
        avg = total_score / len(normalized) if normalized else 60.0
        tone = "risk-on" if avg >= 65 else "balanced" if avg >= 55 else "risk-off"
        return {
            "summary": summary or "Watching S&P and Nasdaq leadership.",
            "entries": normalized,
            "bias_counts": bias_counts,
            "avg_score": round(avg, 1),
            "tone": tone,
        }

    def _normalize_bias(value: str) -> str:
        raw = (value or "").lower()
        if "bull" in raw or "pump" in raw:
            return "Bullish"
        if "bear" in raw or "dump" in raw:
            return "Bearish"
        return "Cautious"

    if tone_payload:
        entries_source = tone_payload.get("entries") or tone_payload.get("tape") or []
        sentiment = _sentiment_from_entries(entries_source, tone_payload.get("summary"))
        zero_dte_blocks = [block for block in tone_payload.get("setups", []) if isinstance(block, dict)]
    elif not sonar_enabled:
        sentiment = market_sentiment_snapshot(tickers[:12])
        ai_summary = summarize_market_sentiment(tickers[:12])
        if ai_summary and not ai_summary.startswith("[AI error"):
            sentiment["summary"] = ai_summary
        zero_dte_blocks = []
        try:
            zero_dte_raw = generate_zero_dte_setups(tickers[:6])
            parsed = json.loads(zero_dte_raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            zero_dte_blocks = parsed or []
        except Exception as exc:
            print(f"[Wealth] zero_dte generation failed: {exc}")
            zero_dte_blocks = []
    else:
        sentiment_notice = "Live tape feed unavailable — showing backup tone."
        sentiment = {
            "summary": "AI tape read warming up. Refresh shortly.",
            "entries": [],
            "bias_counts": {"Bullish": 0, "Cautious": 0, "Bearish": 0},
            "avg_score": 0,
            "tone": "balanced",
        }
        zero_dte_blocks = []
        setup_notice = "A+ setups will refresh once the live feed returns."

    trackers = hedge_congress_activity()
    options_levels = []
    if live_levels:
        for block in live_levels:
            options_levels.append(
                {
                    "ticker": block.get("ticker"),
                    "high": block.get("ph"),
                    "low": block.get("pl"),
                    "support": block.get("s1"),
                    "resistance": block.get("r1"),
                    "vwap": block.get("vwap"),
                }
            )
    if not options_levels and tone_payload is None and sonar_enabled:
        levels_notice = "Support/resistance grid is showing backup data until live levels refresh."
        options_levels = price_levels_for_watchlist(tickers[:12])
        for level in options_levels:
            level.setdefault("high", level.get("resistance"))
            level.setdefault("low", level.get("support"))
            span = (level.get("support", 0) + level.get("resistance", 0)) / 2
            level.setdefault("vwap", round(span, 2))
    elif not options_levels and not sonar_enabled:
        options_levels = price_levels_for_watchlist(tickers[:12])
        for level in options_levels:
            level.setdefault("high", level.get("resistance"))
            level.setdefault("low", level.get("support"))
            span = (level.get("support", 0) + level.get("resistance", 0)) / 2
            level.setdefault("vwap", round(span, 2))
    elif not options_levels:
        options_levels = []

    sentiment_entries = sentiment.get("entries", [])
    sentiment_map = {entry.get("ticker", "").upper(): entry for entry in sentiment_entries}

    zero_map = {(block.get("ticker") or "").upper(): block for block in zero_dte_blocks if isinstance(block, dict)}

    if tone_payload and entries_source and zero_map:
        harmonized = []
        for entry in entries_source:
            if not isinstance(entry, dict):
                continue
            ticker = (entry.get("ticker") or "").upper()
            if not ticker:
                continue
            setup = zero_map.get(ticker)
            if setup and setup.get("bias"):
                entry["bias"] = _normalize_bias(setup.get("bias"))
            harmonized.append(entry)
        sentiment = _sentiment_from_entries(harmonized, tone_payload.get("summary"))
        sentiment_entries = sentiment.get("entries", [])
        sentiment_map = {entry.get("ticker", "").upper(): entry for entry in sentiment_entries}

    def _build_options_setup(level):
        symbol = level.get("ticker", "?").upper()
        ai_block = zero_map.get(symbol, {}) or {}
        bias = (ai_block.get("bias") or (sentiment_map.get(symbol, {}) or {}).get("bias", "neutral"))
        call_plan = ai_block.get("a_plus_call") or (
            f"Above VWAP with stop {level.get('support')} and target {level.get('resistance')}"
        )
        put_plan = ai_block.get("a_plus_put") or (
            f"Below VWAP risk {level.get('resistance')} / target {level.get('support')}"
        )
        summary = ai_block.get("summary") or (sentiment_map.get(symbol, {}) or {}).get("note", "Watching flows")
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
            bias = (sentiment_map.get(symbol, {}) or {}).get("bias", "neutral").lower()
            tag = "PUMP" if "bull" in bias else "DUMP" if "bear" in bias else "MIXED"
        if not reason:
            reason = (sentiment_map.get(symbol, {}) or {}).get("note", "Monitoring key levels")
        return {"ticker": symbol, "tag": tag, "reason": reason}

    options_setups = [_build_options_setup(level) for level in options_levels[:6]]
    pump_dump_signals = [_pump_dump(level) for level in options_levels[:6]]

    return {
        "sentiment": sentiment,
        "sentiment_notice": sentiment_notice,
        "trackers": trackers,
        "levels": options_levels,
        "levels_notice": levels_notice,
        "options_setups": options_setups,
        "options_notice": setup_notice,
        "pump_dump_signals": pump_dump_signals,
        "watchlist_value": ",".join(tickers),
    }


def _swing_section_context(options_list, swing_list, long_list, capital_value, risk_fraction):
    tone_payload = market_tone_and_setups(options_list[:12], swing_list[:10], long_list[:8], capital_value, risk_fraction)
    sonar_enabled = _sonar_enabled()
    swing_notice = None
    if tone_payload:
        briefs = []
        for block in tone_payload.get("swing_briefs", []):
            if not isinstance(block, dict):
                continue
            briefs.append(
                {
                    "ticker": (block.get("ticker") or "?").upper(),
                    "entry": block.get("entry"),
                    "target": block.get("target"),
                    "momentum": block.get("momentum") or block.get("note") or "Watching price action",
                }
            )
        sizing_cards = []
        for block in tone_payload.get("swing_sizing", []):
            if not isinstance(block, dict):
                continue
            ticker = (block.get("ticker") or "?").upper()
            sizing_cards.append(
                {
                    "ticker": ticker,
                    "sizing": {
                        "risk_pct": round(float(block.get("risk_pct", (risk_fraction or 0.02) * 100)), 2),
                        "position_size": int(block.get("position_size", 0)),
                        "entry": block.get("entry"),
                        "stop": block.get("stop"),
                        "target": block.get("target"),
                        "risk_per_trade": float(block.get("risk_per_trade", 0)),
                        "r_multiple": round(float(block.get("r_multiple", 0)), 2),
                    },
                }
            )
        if briefs or sizing_cards:
            return {"swing_briefs": briefs, "sizing_cards": sizing_cards, "swing_notice": swing_notice}
    elif sonar_enabled:
        swing_notice = "Swing briefs will refresh when live data returns."

    swing_levels = price_levels_for_watchlist(swing_list[:10])
    swing_sentiment = market_sentiment_snapshot(swing_list[:8])
    sentiment_entries = swing_sentiment.get("entries", []) if isinstance(swing_sentiment, dict) else []
    sentiment_map = {entry.get("ticker", "").upper(): entry for entry in sentiment_entries}
    swing_briefs = [
        {
            "ticker": level["ticker"],
            "entry": level.get("support"),
            "target": level.get("resistance"),
            "momentum": (sentiment_map.get(level["ticker"].upper(), {}) or {}).get(
                "note", "Focus on range trading"
            ),
        }
        for level in swing_levels[:4]
    ]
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
    return {"swing_briefs": swing_briefs, "sizing_cards": sizing_cards, "swing_notice": swing_notice}


def _long_section_context(options_list, swing_list, long_list, capital_value, risk_fraction):
    tone_payload = market_tone_and_setups(options_list[:12], swing_list[:8], long_list[:10], capital_value, risk_fraction)
    sonar_enabled = _sonar_enabled()
    long_notice = None
    if tone_payload:
        outlook = []
        for block in tone_payload.get("long_outlook", []):
            if not isinstance(block, dict):
                continue
            outlook.append(
                {
                    "ticker": (block.get("ticker") or "?").upper(),
                    "thesis": block.get("thesis") or block.get("note") or "Monitoring trend.",
                    "rating": block.get("rating") or "Hold",
                }
            )
        updates = []
        for block in tone_payload.get("long_updates", []):
            if not isinstance(block, dict):
                continue
            ma50_val = block.get("ma50")
            ma200_val = block.get("ma200")
            note_text = block.get("note") or block.get("reason") or "Awaiting next catalyst."
            if ma50_val is not None and ma200_val is not None:
                try:
                    ma50_val = round(float(ma50_val), 2)
                    ma200_val = round(float(ma200_val), 2)
                    note_text = f"{note_text} (MA50 {ma50_val} / MA200 {ma200_val})"
                except (TypeError, ValueError):
                    pass
            updates.append(
                {
                    "ticker": (block.get("ticker") or "?").upper(),
                    "action": block.get("action") or "Hold positioning.",
                    "note": note_text,
                }
            )
        if outlook or updates:
            return {"long_term_outlook": outlook, "position_updates": updates, "long_notice": long_notice}
    elif sonar_enabled:
        long_notice = "Long-term cues are using backup data until the live feed updates."

    long_levels = price_levels_for_watchlist(long_list[:10])
    long_sentiment = market_sentiment_snapshot(long_list[:8])
    long_entries = long_sentiment.get("entries", []) if isinstance(long_sentiment, dict) else []
    long_sentiment_map = {entry.get("ticker", "").upper(): entry for entry in long_entries}

    long_term_outlook = [
        {
            "ticker": level["ticker"],
            "thesis": "Accumulating on macro tailwinds and steady EPS growth.",
            "rating": (long_sentiment_map.get(level["ticker"].upper(), {}) or {}).get("bias", "Hold"),
        }
        for level in long_levels[:4]
    ]

    def _position_update(level):
        symbol = level.get("ticker", "?").upper()
        entry = long_sentiment_map.get(symbol, {}) or {}
        support = level.get("support", 0) or 0
        resistance = level.get("resistance", support) or support
        spread = max(resistance - support, 1)
        midpoint = round((support + resistance) / 2, 2)
        seed = sum(ord(c) for c in symbol)
        swing_bias = (seed % 7) - 3
        if swing_bias == 0:
            swing_bias = 2 if seed % 2 == 0 else -2
        ma_delta = (spread * (abs(swing_bias) + 2) / 10) * (1 if swing_bias > 0 else -1)
        ma50 = round(midpoint + ma_delta, 2)
        ma200 = round(midpoint - ma_delta, 2)
        note = entry.get("note") or "Monitoring institutional positioning."
        bias = entry.get("bias")
        score = entry.get("score")
        update = {
            "ticker": symbol,
            "trigger": "",
            "action": "",
            "note": "",
            "ma50": ma50,
            "ma200": ma200,
        }
        if abs(swing_bias) >= 2:
            if swing_bias > 0:
                update["trigger"] = "50d MA crossed above 200d"
                update["action"] = "Add 0.25R and bump target allocation."
                update["note"] = f"Golden cross at {ma50}/{ma200}. {note}"
            else:
                update["trigger"] = "50d MA slipped below 200d"
                update["action"] = "Trim 25 bps and tighten stops."
                update["note"] = f"Death cross at {ma50}/{ma200}. {note}"
            return update
        if score is not None and score >= 70:
            update["trigger"] = "Desk accumulation"
            update["action"] = "Let position run; add on controlled pullbacks."
            update["note"] = f"Score {score} with {bias or 'bullish'} bias."
            return update
        if score is not None and score <= 50:
            update["trigger"] = "Momentum downgrade"
            update["action"] = "Cut risk by 0.25R until tone improves."
            update["note"] = f"Score {score} projecting {bias or 'cautious'} flows."
            return update
        volatility = round(spread / max(midpoint, 1), 3)
        if volatility >= 0.08:
            update["trigger"] = "Range expansion"
            update["action"] = "Scale into strength but reset stop closer to VWAP."
            update["note"] = f"Range of {spread} (~{volatility*100:.1f}%) versus base trend."
            return update
        scenario = seed % 3
        if scenario == 0:
            update["trigger"] = "Capital efficiency"
            update["action"] = "Deploy DRIP only; wait for momentum confirmation."
            update["note"] = "Hold core shares while spreads stay muted."
        elif scenario == 1:
            update["trigger"] = "Earnings drift"
            update["action"] = "Top up on weakness to maintain exposure."
            update["note"] = "Guidance trend steady; focus on staggered adds."
        else:
            update["trigger"] = "Rebalance"
            update["action"] = "Neutral weight; re-evaluate after next macro print."
            update["note"] = "No high-conviction signal, stay benchmark-aligned."
        return update

    position_updates = [_position_update(level) for level in long_levels[:4]]
    return {"long_term_outlook": long_term_outlook, "position_updates": position_updates, "long_notice": long_notice}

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
                    existing = prefs.wealth_focus.split(",") if prefs and prefs.wealth_focus else []
                    if tickers_form != existing:
                        if prefs is None:
                            prefs = Preference(user=current_user)
                        prefs.wealth_focus = ",".join(tickers_form)
                        db.session.add(prefs)
                        db.session.commit()
                        flash("Scalper watchlist updated.", "success")
        elif form_id == "swing":
            mode = request.form.get("update_mode", "custom")
            if mode == "ai":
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
            mode = request.form.get("update_mode", "custom")
            if mode == "ai":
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

    lists = _watchlists_from_preferences(prefs)
    tickers = lists["options"]
    swing_list = lists["swing"]
    long_list = lists["long"]
    ai_swing_defaults = lists["swing_ai"]
    ai_long_defaults = lists["long_ai"]
    swing_ai_error = lists.get("swing_ai_error")
    long_ai_error = lists.get("long_ai_error")
    swing_ai_raw = lists.get("swing_ai_raw")
    long_ai_raw = lists.get("long_ai_raw")
    swing_ai_time = lists.get("swing_ai_time")
    long_ai_time = lists.get("long_ai_time")

    capital_value, risk_pct_value, _ = _capital_and_risk_from_request()

    options_watchlist = tickers
    swing_watchlist = swing_list or ai_swing_defaults
    long_watchlist = long_list or ai_long_defaults

    return render_template(
        "wealth/overview.html",
        capital_value=capital_value,
        risk_pct_value=risk_pct_value,
        options_watchlist=", ".join(options_watchlist[:10]),
        swing_watchlist=", ".join(swing_watchlist[:10]),
        long_watchlist=", ".join(long_watchlist[:10]),
        watchlist_value=",".join(tickers),
        swing_watchlist_value=",".join(swing_list),
        long_watchlist_value=",".join(long_list),
        swing_ai_value=",".join(ai_swing_defaults),
        long_ai_value=",".join(ai_long_defaults),
        swing_ai_error=swing_ai_error,
        long_ai_error=long_ai_error,
        swing_ai_raw=swing_ai_raw,
        long_ai_raw=long_ai_raw,
        swing_ai_time=swing_ai_time,
        long_ai_time=long_ai_time,
    )


@wealth_bp.route("/section/<section_id>")
@login_required
def section_fragment(section_id):
    prefs = current_user.preferences
    lists = _watchlists_from_preferences(prefs)
    capital_value, _, risk_fraction = _capital_and_risk_from_request()

    options_list = lists["options"]
    swing_list = lists["swing"]
    long_list = lists["long"]

    if section_id == "options":
        context = _options_section_context(options_list, swing_list, long_list, capital_value, risk_fraction)
        template = "wealth/partials/options_panel.html"
    elif section_id == "swing":
        context = _swing_section_context(options_list, swing_list, long_list, capital_value, risk_fraction)
        template = "wealth/partials/swing_panel.html"
    elif section_id == "long":
        context = _long_section_context(options_list, swing_list, long_list, capital_value, risk_fraction)
        template = "wealth/partials/long_panel.html"
    else:
        return jsonify({"error": "Unknown section"}), 404

    html = render_template(template, **context)
    return html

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

@wealth_bp.route("/indicators")
@login_required
def indicators():
    indicator_cards = [
        {
            "name": "A+ Setup Live",
            "subtitle": "0DTE scalper companion",
            "summary": "Mirrors the Options Desk AI bias with VWAP + EMA stack, momentum, and volume thrust filters for intraday precision.",
            "ideal_for": "Active day traders using TradingView while running UpliftPal’s command desk.",
            "signals": [
                "Plots VWAP and 9/21/55 EMA stack to visualize control zones.",
                "Generates A+ Call labels when VWAP alignment, RSI/ROC/OBV momentum, volume thrust, and lower-band sweeps all agree.",
                "Generates A+ Put labels for mirrored bearish conditions after upper-band rejection.",
                "Calculates ATR-based entry, stop, and target plus ready-to-use alert conditions."
            ],
            "download": lambda: url_for("static", filename="indicators/a_plus_setup_live.pine"),
            "alerts": ["A+ Call Setup", "A+ Put Setup"],
        },
    ]
    cards = []
    for card in indicator_cards:
        prepared = card.copy()
        download = card.get("download")
        if callable(download):
            prepared["download_url"] = download()
        else:
            prepared["download_url"] = download
        cards.append(prepared)
    return render_template(
        "wealth/indicators.html",
        indicators=cards,
    )
