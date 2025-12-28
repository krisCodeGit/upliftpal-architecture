"""Wealth blueprint routes powered by Agentic AI for market intelligence."""

import os
import json
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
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
    summarize_market_sentiment,
    generate_zero_dte_setups,
    generate_watchlist_suggestion,
    market_tone_and_setups,
    market_levels_snapshot,
)
from app import db
from app.models import Preference


DEFAULT_WATCHLIST = "NVDA,TSLA,SPX"  # 3 tickers for Options (0DTE)
DEFAULT_SWING_LIST = "SMCI,LLY,AVGO,XLE,XLF"  # 5 tickers for Swings
DEFAULT_LONG_LIST = "VTI,VOO,XLK,LLY,MSFT"  # 5 tickers for Long-Term
ALT_POOL = ["SMH", "XBI", "IWM", "TLT", "GLD", "USO", "XLK", "XLC", "XLP", "XLI", "ARKK"]
AI_WATCHLIST_TTL_SECONDS = 1800  # fallback TTL when env is unset/invalid
_AI_WATCHLIST_CACHE: dict[str, dict] = {}
_AI_WATCHLIST_REFRESHING: set[str] = set()
ET_ZONE = ZoneInfo("America/New_York")

def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _perplexity_enabled() -> bool:
    provider = (os.getenv("WEALTH_MODEL_PROVIDER") or "").strip().lower()
    return provider in {"perplexity", "sonar"}

def _resolve_wealth_profile(prefs) -> str:
    profile = (prefs.wealth_profile if prefs and prefs.wealth_profile else "foundation").strip().lower()
    if profile not in {"foundation", "operator"}:
        return "foundation"
    return profile

def _is_premium_user() -> bool:
    subscription = current_user.subscription
    return bool(subscription and subscription.is_active())


def _format_et_timestamp(dt: Optional[datetime] = None) -> str:
    when = dt or datetime.now(ET_ZONE)
    value = when.strftime("%I:%M %p ET")
    return value.lstrip("0")

def _normalize_watchlist(raw: str) -> list[str]:
    return [t.strip().upper() for t in raw.split(",") if t.strip()]

_TICKER_STOPWORDS = {
    "I",
    "IM",
    "IVE",
    "ID",
    "DONT",
    "HAVE",
    "TO",
    "PRICE",
    "PRICES",
    "BUY",
    "SELL",
    "HOLD",
    "THE",
    "AND",
    "WITH",
    "FROM",
    "THIS",
    "THAT",
    "YOU",
    "YOUR",
    "ARE",
    "WAS",
    "WERE",
    "WILL",
    "CAN",
    "NOT",
    "YES",
    "NO",
    "NONE",
    "NA",
}


def _sanitize_ticker(value: str) -> str:
    symbol = re.sub(r"[^A-Z\.]", "", str(value).strip().upper())
    if not symbol or not (1 <= len(symbol) <= 5):
        return ""
    if symbol in _TICKER_STOPWORDS:
        return ""
    return symbol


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
        symbol = _sanitize_ticker(item)
        if symbol:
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


def _ai_watchlist_suggestion(mode: str, user_list: str, fallback: str, size: int, force: bool = False):
    """Pull live AI watchlist ideas; fallback to current list if down."""
    base = _normalize_watchlist(user_list) or _normalize_watchlist(fallback)
    timestamp = _format_et_timestamp()
    rationale = []
    try:
        if mode == "long":
            ai_payload = generate_watchlist_suggestion(mode, base, with_rationale=True, force=force)
            if isinstance(ai_payload, dict):
                ai_raw = ai_payload.get("raw")
                parsed = ai_payload.get("tickers") or []
                rationale = ai_payload.get("rationale") or []
            else:
                ai_raw = ai_payload
                parsed = _parse_ticker_list(ai_raw, size)
            if isinstance(ai_raw, str) and ai_raw.strip().startswith("[AI error"):
                return base[:size], ai_raw.strip(), ai_raw.strip(), timestamp, rationale
            if parsed:
                return parsed[:size], None, ai_raw, timestamp, rationale
            return base[:size], "AI returned no tickers", ai_raw, timestamp, rationale
        ai_raw = generate_watchlist_suggestion(mode, base, force=force)
        if isinstance(ai_raw, str) and ai_raw.strip().startswith("[AI error"):
            return base[:size], ai_raw.strip(), ai_raw.strip(), timestamp, rationale
        parsed = _parse_ticker_list(ai_raw, size)
        if parsed:
            return parsed, None, ai_raw, timestamp, rationale
        return base[:size], "AI returned no tickers", ai_raw, timestamp, rationale
    except Exception as exc:
        print(f"[Wealth] AI watchlist suggestion failed mode={mode}: {exc}")
        return base[:size], f"AI watchlist suggestion failed: {exc}", None, timestamp, rationale
    return base[:size], None, None, timestamp, rationale


def _schedule_ai_watchlist_refresh(mode: str, user_list: str, fallback: str, size: int) -> None:
    """Run the expensive AI watchlist call off-thread so page load stays fast."""

    def _task():
        try:
            tickers, error, raw, timestamp, rationale = _ai_watchlist_suggestion(mode, user_list, fallback, size)
            _AI_WATCHLIST_CACHE[mode] = {
                "tickers": tickers,
                "error": error,
                "raw": raw,
                "time": timestamp,
                "rationale": rationale,
                "timestamp": time.time(),
            }
        finally:
            _AI_WATCHLIST_REFRESHING.discard(mode)

    threading.Thread(target=_task, daemon=True).start()


def _cached_ai_watchlist(mode: str, user_list: str, fallback: str, size: int, allow_default: bool = True):
    """Return cached AI watchlist data, triggering a refresh if stale."""
    cache = _AI_WATCHLIST_CACHE.get(mode)
    now = time.time()

    from app.ai import watchlist_cache_ttl
    cache_ttl = watchlist_cache_ttl(mode) or AI_WATCHLIST_TTL_SECONDS

    if cache_ttl == 0:
        return _ai_watchlist_suggestion(mode, user_list, fallback, size, force=True)

    stale = cache_ttl == 0 or cache is None or (now - cache.get("timestamp", 0)) > cache_ttl
    if stale and mode not in _AI_WATCHLIST_REFRESHING:
        _AI_WATCHLIST_REFRESHING.add(mode)
        _schedule_ai_watchlist_refresh(mode, user_list, fallback, size)
    if cache:
        return (
            cache["tickers"],
            cache.get("error"),
            cache.get("raw"),
            cache.get("time"),
            cache.get("rationale", []),
        )
    fallback_list = _normalize_watchlist(user_list) or (_normalize_watchlist(fallback) if allow_default else [])
    return (
        fallback_list[:size],
        "AI suggestion warming up. Try again shortly.",
        None,
        _format_et_timestamp(),
        [],
    )


def _watchlists_from_preferences(prefs) -> dict:
    # Import desk configs to use proper ticker counts
    from app.ai import DESK_CONFIGS

    watchlist_raw = (prefs.wealth_focus if prefs and prefs.wealth_focus else DEFAULT_WATCHLIST)
    tickers = _normalize_watchlist(watchlist_raw) or _normalize_watchlist(DEFAULT_WATCHLIST)

    has_swing_pref = bool(prefs and prefs.swing_watchlist and prefs.swing_watchlist.strip())
    swing_raw = prefs.swing_watchlist if has_swing_pref else ""
    swing_list = _normalize_watchlist(swing_raw) if has_swing_pref else []

    has_long_pref = bool(prefs and prefs.long_watchlist and prefs.long_watchlist.strip())
    long_raw = prefs.long_watchlist if has_long_pref else ""
    long_list = _normalize_watchlist(long_raw) if has_long_pref else []

    # Use ticker counts from DESK_CONFIGS
    swing_count = DESK_CONFIGS["swing"]["ticker_count"]
    long_count = DESK_CONFIGS["long"]["ticker_count"]

    swing_ai, swing_ai_error, swing_ai_raw, swing_ai_time, swing_ai_rationale = _cached_ai_watchlist(
        "swing",
        swing_raw,
        DEFAULT_SWING_LIST,
        size=swing_count,
        allow_default=has_swing_pref,
    )
    long_ai, long_ai_error, long_ai_raw, long_ai_time, long_ai_rationale = _cached_ai_watchlist(
        "long",
        long_raw,
        DEFAULT_LONG_LIST,
        size=long_count,
        allow_default=has_long_pref,
    )

    cached_swing = _AI_WATCHLIST_CACHE.get("swing", {}) or {}
    cached_long = _AI_WATCHLIST_CACHE.get("long", {}) or {}
    swing_input = swing_list if has_swing_pref else (cached_swing.get("tickers") or [])
    long_input = long_list if has_long_pref else (cached_long.get("tickers") or [])
    swing_display = swing_list if has_swing_pref else (cached_swing.get("tickers") or [])
    long_display = long_list if has_long_pref else (cached_long.get("tickers") or [])

    return {
        "options": tickers,
        "swing": swing_list,
        "long": long_list,
        "swing_input": swing_input,
        "long_input": long_input,
        "swing_display": swing_display,
        "long_display": long_display,
        "swing_ai": swing_ai,
        "long_ai": long_ai,
        "swing_ai_error": swing_ai_error,
        "long_ai_error": long_ai_error,
        "swing_ai_raw": swing_ai_raw,
        "long_ai_raw": long_ai_raw,
        "swing_ai_time": swing_ai_time,
        "long_ai_time": long_ai_time,
        "long_ai_rationale": long_ai_rationale,
        "swing_ai_rationale": swing_ai_rationale,
    }

@wealth_bp.route("/watchlist/refresh/<mode>", methods=["POST"])
@login_required
def refresh_watchlist(mode):
    from app.ai import DESK_CONFIGS
    mode = (mode or "").lower()
    prefs = current_user.preferences
    if mode == "swing":
        user_raw = prefs.swing_watchlist if prefs and prefs.swing_watchlist else DEFAULT_SWING_LIST
        fallback = DEFAULT_SWING_LIST
        size = DESK_CONFIGS["swing"]["ticker_count"]
    elif mode == "long":
        user_raw = prefs.long_watchlist if prefs and prefs.long_watchlist else DEFAULT_LONG_LIST
        fallback = DEFAULT_LONG_LIST
        size = DESK_CONFIGS["long"]["ticker_count"]
    else:
        return jsonify({"error": "Unknown watchlist"}), 404
    tickers, error, raw_text, timestamp, rationale = _ai_watchlist_suggestion(mode, user_raw, fallback, size=size, force=True)
    _AI_WATCHLIST_CACHE[mode] = {
        "tickers": tickers,
        "error": error,
        "raw": raw_text,
        "time": timestamp,
        "rationale": rationale,
        "timestamp": time.time(),
    }
    return jsonify(
        {
            "tickers": ", ".join(tickers),
            "time": timestamp,
            "error": error,
            "rationale": rationale,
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
    sonar_enabled = _perplexity_enabled()
    now = datetime.now(ET_ZONE)
    is_weekday = now.weekday() < 5
    is_market_open = (
        is_weekday
        and (now.hour > 9 or (now.hour == 9 and now.minute >= 30))
        and (now.hour < 16 or (now.hour == 16 and now.minute == 0))
    )
    is_extended_hours = False
    if is_weekday and not is_market_open:
        pre_market = (now.hour > 4 or (now.hour == 4 and now.minute >= 0)) and (
            now.hour < 9 or (now.hour == 9 and now.minute < 30)
        )
        after_market = (now.hour > 16 or (now.hour == 16 and now.minute > 0)) and (
            now.hour < 20 or (now.hour == 20 and now.minute == 0)
        )
        is_extended_hours = pre_market or after_market
    options_cache_ttl = _env_int(
        "OPTIONS_DESK_CACHE" if is_market_open else "OPTIONS_DESK_CACHE_AFTER_HOURS",
        60 if is_market_open else 300,
    )
    live_levels = market_levels_snapshot(tickers[:12], cache_ttl=options_cache_ttl)
    options_notice = None
    tone_payload = None
    tone_payload_timed_out = False
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(
        market_tone_and_setups,
        tickers[:12],
        swing_list[:8],
        long_list[:8],
        capital_value,
        risk_fraction,
        cache_ttl=options_cache_ttl,
    )
    try:
        tone_payload = future.result(timeout=4.0)
    except TimeoutError:
        options_notice = "Live tape is syncing; key levels are ready below."
        tone_payload_timed_out = True
    except Exception:
        tone_payload = None
    finally:
        executor.shutdown(wait=False)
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
        ai_summary = summarize_market_sentiment(tickers[:12], cache_ttl=options_cache_ttl)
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
        sentiment_notice = (
            "Live tape is syncing — showing backup tone."
            if tone_payload_timed_out
            else "Live tape feed unavailable — showing backup tone."
        )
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

    if sonar_enabled and tone_payload:
        if not entries_source and not sentiment_notice:
            sentiment_notice = "Live tape is sparse — showing partial Pal_SR data."
        if not zero_dte_blocks and not setup_notice:
            setup_notice = "0DTE setups pending — showing partial Pal_SR data."
        if not options_levels and not levels_notice:
            levels_notice = "Levels unavailable — showing partial Pal_SR data."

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

    options_notice_final = options_notice or setup_notice
    return {
        "sentiment": sentiment,
        "sentiment_notice": sentiment_notice,
        "trackers": trackers,
        "levels": options_levels,
        "levels_notice": levels_notice,
        "options_setups": options_setups,
        "options_notice": options_notice_final,
        "pump_dump_signals": pump_dump_signals,
        "watchlist_value": ",".join(tickers),
        "is_market_open": is_market_open,
        "is_extended_hours": is_extended_hours,
    }


def _swing_section_context(options_list, swing_list, long_list, capital_value, risk_fraction):
    tone_payload = market_tone_and_setups(options_list[:12], swing_list[:10], long_list[:8], capital_value, risk_fraction)
    sonar_enabled = _perplexity_enabled()
    swing_notice = None
    trackers = hedge_congress_activity()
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
            return {
                "swing_briefs": briefs,
                "sizing_cards": sizing_cards,
                "swing_notice": swing_notice,
                "trackers": trackers,
            }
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
    return {
        "swing_briefs": swing_briefs,
        "sizing_cards": sizing_cards,
        "swing_notice": swing_notice,
        "trackers": trackers,
    }


def _long_section_context(options_list, swing_list, long_list, capital_value, risk_fraction):
    tone_payload = market_tone_and_setups(options_list[:12], swing_list[:8], long_list[:10], capital_value, risk_fraction)
    sonar_enabled = _perplexity_enabled()
    long_notice = None
    trackers = hedge_congress_activity()

    # Create a map of user's watchlist tickers for filtering
    user_tickers_upper = {ticker.upper() for ticker in long_list[:8]}

    if tone_payload:
        # Build AI outlook map from the payload
        ai_outlook_map = {}
        for block in tone_payload.get("long_outlook", []):
            if not isinstance(block, dict):
                continue
            ticker = (block.get("ticker") or "").upper()
            if ticker:
                ai_outlook_map[ticker] = {
                    "thesis": block.get("thesis") or block.get("note") or "Monitoring trend.",
                    "rating": block.get("rating") or "Hold",
                }

        # Build AI updates map from the payload
        ai_updates_map = {}
        for block in tone_payload.get("long_updates", []):
            if not isinstance(block, dict):
                continue
            ticker = (block.get("ticker") or "").upper()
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
            if ticker:
                ai_updates_map[ticker] = {
                    "action": block.get("action") or "Hold positioning.",
                    "note": note_text,
                }

        # Build outlook using ONLY user's watchlist tickers (in order)
        outlook = []
        num_holdings = len(long_list[:8])
        equal_allocation_pct = round(100 / num_holdings, 1) if num_holdings > 0 else 0

        for ticker in long_list[:8]:
            ticker_upper = ticker.upper()
            ai_data = ai_outlook_map.get(ticker_upper, {})

            # Calculate position sizing based on equal allocation
            allocation_amount = round(capital_value * (equal_allocation_pct / 100), 0) if capital_value else None

            outlook.append({
                "ticker": ticker_upper,
                "thesis": ai_data.get("thesis", "Accumulating on macro tailwinds and steady EPS growth."),
                "rating": ai_data.get("rating", "Hold"),
                "allocation_pct": equal_allocation_pct,
                "allocation_amount": int(allocation_amount) if allocation_amount else None,
            })

        # Build position updates using ONLY user's watchlist tickers (in order)
        updates = []
        for ticker in long_list[:5]:
            ticker_upper = ticker.upper()
            ai_update = ai_updates_map.get(ticker_upper, {})
            updates.append({
                "ticker": ticker_upper,
                "action": ai_update.get("action", "Hold positioning."),
                "note": ai_update.get("note", "Monitoring institutional positioning."),
            })

        if outlook or updates:
            return {
                "long_term_outlook": outlook,
                "position_updates": updates,
                "long_notice": long_notice,
                "trackers": trackers,
            }
    elif sonar_enabled:
        long_notice = "Long-term cues are using backup data until the live feed updates."

    # Use the actual user's long watchlist, not generated levels
    long_sentiment = market_sentiment_snapshot(long_list[:8])
    long_entries = long_sentiment.get("entries", []) if isinstance(long_sentiment, dict) else []
    long_sentiment_map = {entry.get("ticker", "").upper(): entry for entry in long_entries}

    # Calculate equal allocation across holdings
    num_holdings = len(long_list[:8])
    equal_allocation_pct = round(100 / num_holdings, 1) if num_holdings > 0 else 0

    # Build outlook from user's actual watchlist tickers with position sizing
    long_term_outlook = []
    for ticker in long_list[:8]:
        ticker_upper = ticker.upper()
        allocation_amount = round(capital_value * (equal_allocation_pct / 100), 0) if capital_value else None

        long_term_outlook.append({
            "ticker": ticker_upper,
            "thesis": "Accumulating on macro tailwinds and steady EPS growth.",
            "rating": (long_sentiment_map.get(ticker_upper, {}) or {}).get("bias", "Hold"),
            "allocation_pct": equal_allocation_pct,
            "allocation_amount": int(allocation_amount) if allocation_amount else None,
        })

    # Get price levels only for generating position update data (not for outlook)
    long_levels_for_updates = price_levels_for_watchlist(long_list[:8])
    levels_map = {level.get("ticker", "").upper(): level for level in long_levels_for_updates}

    def _position_update(ticker):
        symbol = ticker.upper()
        entry = long_sentiment_map.get(symbol, {}) or {}
        level = levels_map.get(symbol, {})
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

    # Generate position updates for user's watchlist tickers
    position_updates = [_position_update(ticker) for ticker in long_list[:5]]
    return {
        "long_term_outlook": long_term_outlook,
        "position_updates": position_updates,
        "long_notice": long_notice,
        "trackers": trackers
    }

@wealth_bp.route("/", methods=["GET", "POST"])
@login_required
def overview():
    prefs = current_user.preferences
    wealth_profile = _resolve_wealth_profile(prefs)
    now = datetime.utcnow()
    first_visit_wealth = current_user.visited_wealth_at is None
    if first_visit_wealth:
        current_user.visited_wealth_at = now
        db.session.commit()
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
                if len(swing_form) > 5:
                    if _is_premium_user():
                        flash("Tip: For best performance, keep this list to ~6 tickers. Larger lists may load slower.", "info")
                    else:
                        flash("Free tier is limited to 5 tickers on the Swing desk.", "warning")
                        return redirect(url_for("wealth.overview"))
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
                if len(long_form) > 6:
                    if _is_premium_user():
                        flash("Tip: For best performance, keep this list to ~8 tickers. Larger lists may load slower.", "info")
                    else:
                        flash("Free tier is limited to 6 tickers on the Long-term desk.", "warning")
                        return redirect(url_for("wealth.overview"))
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
    long_ai_rationale = lists.get("long_ai_rationale")
    swing_ai_time = lists.get("swing_ai_time")
    long_ai_time = lists.get("long_ai_time")

    capital_value, risk_pct_value, _ = _capital_and_risk_from_request()

    now = datetime.now(ET_ZONE)
    is_weekday = now.weekday() < 5
    is_market_open = (
        is_weekday
        and (now.hour > 9 or (now.hour == 9 and now.minute >= 30))
        and (now.hour < 16 or (now.hour == 16 and now.minute == 0))
    )
    options_cache_ttl = _env_int(
        "OPTIONS_DESK_CACHE" if is_market_open else "OPTIONS_DESK_CACHE_AFTER_HOURS",
        60 if is_market_open else 300,
    )
    swing_cache_ttl = _env_int("SWING_DESK_CACHE", 1800)
    long_cache_ttl = _env_int("INVESTMENT_DESK_CACHE", 3600)

    options_watchlist = tickers
    swing_watchlist = lists.get("swing_display", swing_list)
    long_watchlist = lists.get("long_display", long_list)

    return render_template(
        "wealth/overview.html",
        capital_value=capital_value,
        risk_pct_value=risk_pct_value,
        options_watchlist=", ".join(options_watchlist[:10]),
        swing_watchlist=", ".join(swing_watchlist[:10]),
        long_watchlist=", ".join(long_watchlist[:10]),
        options_cache_ttl_ms=options_cache_ttl * 1000,
        swing_cache_ttl_ms=swing_cache_ttl * 1000,
        long_cache_ttl_ms=long_cache_ttl * 1000,
        watchlist_value=",".join(tickers),
    swing_watchlist_value=",".join(lists.get("swing_input", swing_list)),
    long_watchlist_value=",".join(lists.get("long_input", long_list)),
        swing_ai_value=",".join(ai_swing_defaults),
        long_ai_value=",".join(ai_long_defaults),
        swing_ai_error=swing_ai_error,
        long_ai_error=long_ai_error,
        swing_ai_raw=swing_ai_raw,
        long_ai_raw=long_ai_raw,
        swing_ai_time=swing_ai_time,
        long_ai_time=long_ai_time,
        long_ai_rationale=long_ai_rationale,
        wealth_profile=wealth_profile,
        first_visit_wealth=first_visit_wealth,
    )


@wealth_bp.route("/section/<section_id>")
@login_required
def section_fragment(section_id):
    prefs = current_user.preferences
    wealth_profile = _resolve_wealth_profile(prefs)
    if wealth_profile == "foundation" and section_id in {"options", "swing"}:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return (
                "<p class=\"microcopy text-muted\">This desk is hidden for Foundation Builder. "
                "Switch profiles in Settings to unlock advanced desks.</p>"
            )
        flash("That desk is hidden for Foundation Builder. Switching you to Investments.", "info")
        return redirect(url_for("wealth.overview"))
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
        context["long_ai_rationale"] = lists.get("long_ai_rationale", [])
        context["long_ai_value"] = ",".join(lists.get("long_ai", []))
        template = "wealth/partials/long_panel.html"
    else:
        return jsonify({"error": "Unknown section"}), 404

    html = render_template(template, **context)
    return html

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
