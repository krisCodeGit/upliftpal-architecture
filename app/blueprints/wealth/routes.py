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
    notable_disclosures,
    position_sizing_advice,
    price_levels_for_watchlist,
)
from app.ai import (
    generate_watchlist_suggestion,
    options_desk_snapshot,
    swings_desk_snapshot,
    investments_desk_snapshot,
    _is_market_holiday,
    _is_market_open,
    mask_provider_names_for_ui,
    watchlist_cache_ttl,
    watchlist_discovery_seed,
)
from app import db
from app.models import Preference

ALT_POOL = ["SMH", "XBI", "IWM", "TLT", "GLD", "USO", "XLK", "XLC", "XLP", "XLI", "ARKK"]
AI_WATCHLIST_TTL_SECONDS = 1800  # fallback TTL when env is unset/invalid
_AI_WATCHLIST_CACHE: dict[str, dict] = {}
_AI_WATCHLIST_REFRESHING: set[str] = set()
ET_ZONE = ZoneInfo("America/New_York")
PAL_FETCHING_IDEAS_MESSAGE = "Pal is fetching fresh ideas..."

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


def _format_ai_cache_display_time(label: Optional[str], cache: dict | None) -> Optional[str]:
    timestamp = (cache or {}).get("timestamp")
    if not timestamp:
        return label
    try:
        when = datetime.fromtimestamp(float(timestamp), ET_ZONE)
    except Exception:
        return label
    return when.strftime("%I:%M %p ET").lstrip("0")

def _normalize_watchlist(raw: str) -> list[str]:
    return [t.strip().upper() for t in raw.split(",") if t.strip()]


def _discovery_watchlist_csv(mode: str) -> str:
    return ",".join(watchlist_discovery_seed(mode))


def _pal_is_processing_error(error: Optional[str]) -> bool:
    return isinstance(error, str) and error.startswith(PAL_FETCHING_IDEAS_MESSAGE)


def _pal_refresh_error(has_user_list: bool) -> str:
    if has_user_list:
        return "Pal could not refresh ideas right now. Keeping your current list."
    return "Pal could not refresh ideas right now. Try Refresh again in a moment."


def _pal_verify_error(has_user_list: bool) -> str:
    if has_user_list:
        return "Pal could not verify stronger ideas right now. Keeping your current list."
    return "Pal could not verify fresh ideas right now. Try Refresh again in a moment."


def _ai_watchlist_cache_key(mode: str, user_list: str, fallback: str) -> str:
    base = _normalize_watchlist(user_list) or _normalize_watchlist(fallback)
    base_key = ",".join(base[:12]) or "none"
    user_key = str(getattr(current_user, "id", "anon") or "anon")
    return f"{user_key}:{mode}:{base_key}"


def _ai_watchlist_cache_state(mode: str, user_list: str, fallback: str) -> tuple[str, dict | None, int, bool]:
    cache_key = _ai_watchlist_cache_key(mode, user_list, fallback)
    cache = _AI_WATCHLIST_CACHE.get(cache_key)
    from app.ai import watchlist_cache_ttl
    cache_ttl = watchlist_cache_ttl(mode) or AI_WATCHLIST_TTL_SECONDS
    now = time.time()
    stale = cache_ttl == 0 or cache is None or (now - cache.get("timestamp", 0)) > cache_ttl
    return cache_key, cache, cache_ttl, stale


def _ai_watchlist_cache_is_stale(mode: str, cache: dict | None) -> bool:
    if not cache:
        return False
    cache_ttl = watchlist_cache_ttl(mode) or AI_WATCHLIST_TTL_SECONDS
    if cache_ttl <= 0:
        return True
    timestamp = cache.get("timestamp", 0)
    return not timestamp or (time.time() - timestamp) > cache_ttl

_TICKER_STOPWORDS = {
    # pronouns / contractions
    "I", "IM", "IVE", "ID", "MY", "ME", "WE", "US", "IT", "ITS",
    # common verbs / auxiliaries
    "DONT", "HAVE", "TO", "ARE", "WAS", "WERE", "WILL", "CAN", "NOT",
    "IS", "DO", "DID", "HAS", "HAD", "GET", "GOT", "LET", "MAY",
    "BE", "BEEN", "DOES",
    # articles / prepositions / conjunctions
    "THE", "AND", "WITH", "FROM", "THIS", "THAT", "FOR", "BUT", "OR",
    "AT", "IN", "ON", "BY", "AN", "IF", "SO", "UP",
    "YOU", "YOUR", "AS", "OF",
    # affirmatives / negatives
    "YES", "NO", "NONE", "NA", "OK",
    # trading action words
    "BUY", "SELL", "HOLD", "LONG", "PUT", "CALL",
    "TRADE", "SHORT", "SWING", "ENTRY", "EXIT", "STOP",
    "PRICE", "PRICES",
    # time references
    "AM", "PM", "ET", "EST", "EDT", "NOW", "TODAY", "WEEK",
    # common noise (OPEN=Opendoor, LOW=Lowes are real tickers — excluded)
    "LIVE", "DATA", "NOTE", "ALERT", "NEWS", "TOP",
    "HIGH", "CLOSE",
    # placeholders Perplexity sometimes emits
    "TBD", "TBA",
    # company names Perplexity uses instead of real ticker symbols
    "ALCOA", "CIENA",
}


def _sanitize_ticker(value: str) -> str:
    symbol = re.sub(r"[^A-Z\.]", "", str(value).strip().upper())
    if not symbol or not (1 <= len(symbol) <= 5):
        return ""
    if symbol in _TICKER_STOPWORDS:
        return ""
    return symbol


def _normalize_and_validate_watchlist(raw: str) -> tuple[list[str], list[str]]:
    """Parse, validate, and deduplicate watchlist input.

    Handles commas and spaces as delimiters.
    Returns (valid_tickers, rejected_tokens).
    """
    tokens = re.split(r"[,\s]+", (raw or "").strip())
    valid: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        token = token.strip()
        if not token:
            continue
        symbol = _sanitize_ticker(token)
        if symbol and symbol not in seen:
            valid.append(symbol)
            seen.add(symbol)
        elif not symbol:
            rejected.append(token.upper())
    return valid, rejected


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
    pool = list(dict.fromkeys(baseline))
    if not pool:
        return _normalize_watchlist(fallback)
    rnd = random.Random(f"{date.today().isoformat()}-{base_list}-{size}")
    rnd.shuffle(pool)
    return pool[: min(size, len(pool))]


def _ai_watchlist_suggestion(mode: str, user_list: str, fallback: str, size: int, force: bool = False):
    """Pull live AI watchlist ideas; fallback to current list if down."""
    base = _normalize_watchlist(user_list) or _normalize_watchlist(fallback)
    has_user_list = bool(_normalize_watchlist(user_list))
    timestamp = _format_et_timestamp()
    rationale = []
    try:
        ai_payload = generate_watchlist_suggestion(mode, base, with_rationale=True, force=force)
        if isinstance(ai_payload, dict):
            ai_raw = ai_payload.get("raw")
            parsed = ai_payload.get("tickers") or []
            rationale = ai_payload.get("rationale") or []
        else:
            ai_raw = ai_payload
            parsed = _parse_ticker_list(ai_raw, size)
        if isinstance(ai_raw, str) and ai_raw.strip().startswith("[AI error"):
            return base[:size], _pal_refresh_error(has_user_list), ai_raw.strip(), timestamp, rationale
        if parsed:
            return parsed[:size], None, ai_raw, timestamp, rationale
        return base[:size], _pal_verify_error(has_user_list), ai_raw, timestamp, rationale
    except Exception as exc:
        print(f"[Wealth] AI watchlist suggestion failed mode={mode}: {exc}")
        return base[:size], _pal_refresh_error(has_user_list), None, timestamp, rationale
    return base[:size], None, None, timestamp, rationale


def _schedule_ai_watchlist_refresh(mode: str, user_list: str, fallback: str, size: int) -> None:
    """Run the expensive AI watchlist call off-thread so page load stays fast."""
    cache_key = _ai_watchlist_cache_key(mode, user_list, fallback)

    def _task():
        try:
            tickers, error, raw, timestamp, rationale = _ai_watchlist_suggestion(mode, user_list, fallback, size)
            _AI_WATCHLIST_CACHE[cache_key] = {
                "tickers": tickers,
                "error": error,
                "raw": raw,
                "time": timestamp,
                "rationale": rationale,
                "timestamp": time.time(),
            }
        finally:
            _AI_WATCHLIST_REFRESHING.discard(cache_key)

    threading.Thread(target=_task, daemon=True).start()


def _cached_ai_watchlist(mode: str, user_list: str, fallback: str, size: int, allow_default: bool = True):
    """Return cached AI watchlist data, triggering a refresh if stale."""
    cache_key, cache, cache_ttl, stale = _ai_watchlist_cache_state(mode, user_list, fallback)

    if cache_ttl == 0:
        return _ai_watchlist_suggestion(mode, user_list, fallback, size, force=True)

    if stale and not cache and cache_key not in _AI_WATCHLIST_REFRESHING:
        _AI_WATCHLIST_REFRESHING.add(cache_key)
        _schedule_ai_watchlist_refresh(mode, user_list, fallback, size)
    if cache:
        error = mask_provider_names_for_ui(cache.get("error"))
        if error and cache.get("tickers") and _pal_is_processing_error(error):
            error = None
        return (
            cache["tickers"],
            error,
            cache.get("raw"),
            cache.get("time"),
            cache.get("rationale", []),
        )
    fallback_list = _normalize_watchlist(user_list) or (_normalize_watchlist(fallback) if allow_default else [])
    return (
        fallback_list[:size],
        PAL_FETCHING_IDEAS_MESSAGE,
        None,
        _format_et_timestamp(),
        [],
    )


def _watchlists_from_preferences(prefs) -> dict:
    # Import desk configs to use proper ticker counts
    from app.ai import DESK_CONFIGS

    tickers = []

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
        _discovery_watchlist_csv("swing"),
        size=swing_count,
        allow_default=has_swing_pref,
    )
    long_ai, long_ai_error, long_ai_raw, long_ai_time, long_ai_rationale = _cached_ai_watchlist(
        "long",
        long_raw,
        _discovery_watchlist_csv("long"),
        size=long_count,
        allow_default=has_long_pref,
    )

    swing_cache_key = _ai_watchlist_cache_key("swing", swing_raw, _discovery_watchlist_csv("swing"))
    long_cache_key = _ai_watchlist_cache_key("long", long_raw, _discovery_watchlist_csv("long"))
    cached_swing = _AI_WATCHLIST_CACHE.get(swing_cache_key, {}) or {}
    cached_long = _AI_WATCHLIST_CACHE.get(long_cache_key, {}) or {}
    swing_ai_cache_stale = _ai_watchlist_cache_is_stale("swing", cached_swing)
    long_ai_cache_stale = _ai_watchlist_cache_is_stale("long", cached_long)
    swing_ai_time = _format_ai_cache_display_time(swing_ai_time, cached_swing)
    long_ai_time = _format_ai_cache_display_time(long_ai_time, cached_long)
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
        "swing_ai_cache_ts": cached_swing.get("timestamp"),
        "long_ai_cache_ts": cached_long.get("timestamp"),
        "swing_ai_cache_stale": swing_ai_cache_stale,
        "long_ai_cache_stale": long_ai_cache_stale,
        "swing_ai_cache_ttl_ms": max(0, int((watchlist_cache_ttl("swing") or AI_WATCHLIST_TTL_SECONDS) * 1000)),
        "long_ai_cache_ttl_ms": max(0, int((watchlist_cache_ttl("long") or AI_WATCHLIST_TTL_SECONDS) * 1000)),
        "long_ai_rationale": long_ai_rationale,
        "swing_ai_rationale": swing_ai_rationale,
    }


def _watchlist_refresh_seed(mode: str, prefs) -> tuple[str, str, int]:
    from app.ai import DESK_CONFIGS

    if mode == "swing":
        user_raw = prefs.swing_watchlist if prefs and prefs.swing_watchlist else ""
        fallback = _discovery_watchlist_csv("swing")
        size = DESK_CONFIGS["swing"]["ticker_count"]
    elif mode == "long":
        user_raw = prefs.long_watchlist if prefs and prefs.long_watchlist else ""
        fallback = _discovery_watchlist_csv("long")
        size = DESK_CONFIGS["long"]["ticker_count"]
    else:
        raise ValueError(f"Unknown watchlist mode: {mode}")
    return user_raw, fallback, size


def _persist_watchlist(prefs, mode: str, items: list[str]) -> tuple[Preference, str]:
    normalized = [ticker for ticker in (_normalize_watchlist(",".join(items)) if items else []) if ticker]
    if mode == "swing":
        limit = 5 if not _is_premium_user() else 10
        normalized = normalized[:limit]
        if prefs is None:
            prefs = Preference(user=current_user)
        prefs.swing_watchlist = ",".join(normalized)
        saved = prefs.swing_watchlist
    elif mode == "long":
        limit = 6 if not _is_premium_user() else 12
        normalized = normalized[:limit]
        if prefs is None:
            prefs = Preference(user=current_user)
        prefs.long_watchlist = ",".join(normalized)
        saved = prefs.long_watchlist
    else:
        raise ValueError(f"Unknown watchlist mode: {mode}")
    db.session.add(prefs)
    db.session.commit()
    return prefs, saved


def _render_section_fragment_html(
    section_id: str,
    options_list,
    swing_list,
    long_list,
    capital_value,
    risk_fraction,
    wealth_profile: str,
    force_refresh: bool = False,
    manual_refresh: bool = False,
) -> str:
    if section_id == "options":
        context = _options_section_context(
            options_list,
            swing_list,
            long_list,
            capital_value,
            risk_fraction,
            manual_refresh=manual_refresh,
        )
        template = "wealth/partials/options_panel.html"
    elif section_id == "swing":
        context = _swing_section_context(
            options_list,
            swing_list,
            long_list,
            capital_value,
            risk_fraction,
            force=force_refresh,
        )
        template = "wealth/partials/swing_panel.html"
    elif section_id == "long":
        context = _long_section_context(
            options_list,
            swing_list,
            long_list,
            capital_value,
            risk_fraction,
            wealth_profile,
            force=force_refresh,
        )
        template = "wealth/partials/long_panel.html"
    else:
        raise ValueError(f"Unknown section: {section_id}")
    return render_template(template, **context)

@wealth_bp.route("/watchlist/refresh/<mode>", methods=["POST"])
@login_required
def refresh_watchlist(mode):
    mode = (mode or "").lower()
    prefs = current_user.preferences
    if mode == "options":
        now = datetime.now(ET_ZONE)
        is_market_open = _is_market_open(now)
        cache_only = not is_market_open
        payload = options_desk_snapshot(
            force=not cache_only,
            cache_only=cache_only,
            preserve_cached_on_failure=not cache_only,
        )
        tickers = [
            item.get("ticker")
            for item in (payload.get("candidates") or [])
            if isinstance(item, dict) and item.get("ticker")
        ]
        return jsonify(
            {
                "tickers": ", ".join(tickers),
                "time": payload.get("as_of_et"),
                "error": None,
                "rationale": [],
            }
        )
    if mode not in {"swing", "long"}:
        return jsonify({"error": "Unknown watchlist"}), 404
    user_raw, fallback, size = _watchlist_refresh_seed(mode, prefs)
    tickers, error, raw_text, timestamp, rationale = _ai_watchlist_suggestion(mode, user_raw, fallback, size=size, force=True)
    error = mask_provider_names_for_ui(error)
    if tickers and error and _pal_is_processing_error(error):
        error = None
    cache_key = _ai_watchlist_cache_key(mode, user_raw, fallback)
    _AI_WATCHLIST_CACHE[cache_key] = {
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
            "cache_timestamp": time.time(),
        }
    )


@wealth_bp.route("/watchlist/apply/<mode>", methods=["POST"])
@login_required
def apply_watchlist(mode):
    mode = (mode or "").lower()
    if mode not in {"swing", "long"}:
        return jsonify({"error": "Unknown watchlist"}), 404

    prefs = current_user.preferences
    wealth_profile = _resolve_wealth_profile(prefs)
    if wealth_profile == "foundation" and mode == "swing":
        return jsonify({"error": "This desk is hidden for Foundation Builder."}), 403

    try:
        user_raw, fallback, size = _watchlist_refresh_seed(mode, prefs)
        request_payload = request.get_json(silent=True) or {}
        visible_raw = request_payload.get("visible_tickers") if isinstance(request_payload, dict) else ""
        visible_tickers = _normalize_watchlist(visible_raw or "")[:size]
        cache_key, cache, _, stale = _ai_watchlist_cache_state(mode, user_raw, fallback)
        if visible_tickers:
            tickers = visible_tickers
            raw_text = None
            timestamp = _format_et_timestamp()
            rationale = []
            error = None
            if cache and not stale and cache.get("tickers"):
                cached_tickers = list(cache.get("tickers") or [])[:size]
                if cached_tickers == tickers:
                    error = mask_provider_names_for_ui(cache.get("error"))
                    if tickers and error and _pal_is_processing_error(error):
                        error = None
                    raw_text = cache.get("raw")
                    timestamp = cache.get("time") or timestamp
                    rationale = cache.get("rationale") or []
        elif cache and not stale and cache.get("tickers"):
            tickers = list(cache.get("tickers") or [])[:size]
            error = mask_provider_names_for_ui(cache.get("error"))
            if tickers and error and _pal_is_processing_error(error):
                error = None
            raw_text = cache.get("raw")
            timestamp = cache.get("time")
            rationale = cache.get("rationale") or []
        else:
            tickers, error, raw_text, timestamp, rationale = _ai_watchlist_suggestion(
                mode,
                user_raw,
                fallback,
                size=size,
                force=True,
            )
            error = mask_provider_names_for_ui(error)
            if tickers and error and _pal_is_processing_error(error):
                error = None
            _AI_WATCHLIST_CACHE[cache_key] = {
                "tickers": tickers,
                "error": error,
                "raw": raw_text,
                "time": timestamp,
                "rationale": rationale,
                "timestamp": time.time(),
            }

        prefs, saved_watchlist = _persist_watchlist(prefs, mode, tickers)
        capital_value, _, risk_fraction = _capital_and_risk_from_request()
        options_list: list[str] = []
        swing_list = _normalize_watchlist(prefs.swing_watchlist or "") if prefs and prefs.swing_watchlist else []
        long_list = _normalize_watchlist(prefs.long_watchlist or "") if prefs and prefs.long_watchlist else []
        section_html = _render_section_fragment_html(
            "swing" if mode == "swing" else "long",
            options_list,
            swing_list,
            long_list,
            capital_value,
            risk_fraction,
            wealth_profile,
            force_refresh=True,
        )
        return jsonify(
            {
                "tickers": ", ".join(tickers),
                "watchlist": saved_watchlist,
                "time": timestamp,
                "error": error,
                "rationale": rationale,
                "section_html": section_html,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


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


def _parse_capital_input(raw: str) -> Optional[float]:
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", raw)
    if cleaned in {"", "-", "."}:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def _swing_risk_fraction(level: str) -> Optional[float]:
    key = (level or "").strip().lower()
    if key == "low":
        return 0.01
    if key == "medium":
        return 0.02
    if key == "high":
        return 0.03
    return None




def _options_section_context(tickers, swing_list, long_list, capital_value, risk_fraction, manual_refresh: bool = False):
    now = datetime.now(ET_ZONE)
    is_market_open = _is_market_open(now)
    is_extended_hours = False
    if now.weekday() < 5 and not is_market_open and not _is_market_holiday(now.date()):
        pre_market = (now.hour > 4 or (now.hour == 4 and now.minute >= 0)) and (
            now.hour < 9 or (now.hour == 9 and now.minute < 30)
        )
        after_market = (now.hour > 16 or (now.hour == 16 and now.minute > 0)) and (
            now.hour < 20 or (now.hour == 20 and now.minute == 0)
        )
        is_extended_hours = pre_market or after_market

    snapshot = options_desk_snapshot(
        force=manual_refresh and is_market_open,
        cache_only=not is_market_open,
        preserve_cached_on_failure=manual_refresh and is_market_open,
    )
    candidates = snapshot.get("candidates") or []
    levels = snapshot.get("levels") or []
    plans = snapshot.get("plans") or []
    options_notice = None
    options_closed_notice = None
    options_subtext = None
    levels_notice = None
    plans_notice = None

    if not candidates:
        options_notice = "Pal could not verify strong same-day option setups right now. Try Refresh again in a few minutes."
    has_options_data = bool(snapshot.get("_cache_hit")) or bool(candidates) or bool(levels) or bool(plans)
    strict_closed_notice, strict_empty_notice = _options_section_notice(now, has_options_data)
    if strict_closed_notice:
        options_closed_notice = strict_closed_notice
        options_notice = None
    if strict_empty_notice:
        options_notice = strict_empty_notice
    if snapshot.get("used_fallback") and not options_notice:
        options_notice = "No A+ 0DTE setups right now."
        options_subtext = "Showing the next-best liquid opportunities. Confirm on chart before entry."
    if candidates and not levels:
        levels_notice = "Could not verify live levels for selected tickers. Try refresh."
    if levels and not plans:
        plans_notice = "Trade plans are still syncing. Refresh in a moment."

    return {
        "options_as_of": snapshot.get("as_of_et"),
        "options_as_of_time": _format_as_of_time(snapshot.get("as_of_et")),
        "options_tier": snapshot.get("tier"),
        "options_candidates": candidates,
        "options_levels": levels,
        "options_plans": plans,
        "options_notice": options_notice,
        "options_closed_notice": options_closed_notice,
        "options_subtext": options_subtext,
        "levels_notice": levels_notice,
        "plans_notice": plans_notice,
        "is_market_open": is_market_open,
        "is_extended_hours": is_extended_hours,
    }


def _format_as_of_time(as_of: Optional[str]) -> Optional[str]:
    if not as_of:
        return None
    match = re.search(r"(\\d{1,2}):(\\d{2})", as_of)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    period = "am" if hour < 12 else "pm"
    hour12 = hour % 12
    if hour12 == 0:
        hour12 = 12
    return f"{hour12}:{minute:02d}{period} EST"


def _options_section_notice(now: datetime, has_data: bool) -> tuple[Optional[str], Optional[str]]:
    if _is_market_open(now):
        return None, None
    is_holiday = _is_market_holiday(now.date())
    if has_data:
        closed_notice = (
            "Markets are closed for the holiday. Showing the last reliable options view; prices and levels may not be live."
            if is_holiday
            else "Markets are closed. Showing the last reliable options view; prices and levels may not be live."
        )
        return closed_notice, None
    empty_notice = (
        "Markets are closed for the holiday. Options content will update when the market reopens."
        if is_holiday
        else "Markets are closed. Options content will update at the next market open."
    )
    return None, empty_notice


def _swing_section_context(options_list, swing_list, long_list, capital_value, risk_fraction, force: bool = False):
    snapshot = swings_desk_snapshot(force=force, watchlist=swing_list, cache_only=False)
    watchlist_updates = snapshot.get("watchlist_updates") or []
    prefs = current_user.preferences
    swing_capital = prefs.swing_capital if prefs else None
    swing_risk_level = (prefs.swing_risk_level or "") if prefs else ""
    if not swing_risk_level:
        swing_risk_level = "Medium"
    swing_risk_fraction = _swing_risk_fraction(swing_risk_level)
    if not swing_capital:
        swing_capital = capital_value if isinstance(capital_value, (int, float)) else 10000
    # Position sizing uses real Perplexity levels where available, with
    # hash-based fallback per ticker.  The enhanced swings_watchlist_updates()
    # returns numeric support/resistance alongside the existing fields.
    sizing_tickers = swing_list[:8]
    sizing_rows: list[dict] = []
    estimated_tickers: list[str] = []
    if swing_capital and swing_risk_fraction and sizing_tickers:
        # Build real levels map from watchlist updates
        real_levels: dict[str, dict] = {}
        for update in watchlist_updates:
            t = update.get("ticker")
            s = update.get("support")
            r = update.get("resistance")
            if t and s is not None and r is not None:
                real_levels[t] = {"support": s, "resistance": r}

        # Hash fallback for tickers missing real levels
        fallback_tickers = [t for t in sizing_tickers if t not in real_levels]
        fallback_map: dict[str, dict] = {}
        if fallback_tickers:
            for fl in price_levels_for_watchlist(fallback_tickers):
                fallback_map[fl["ticker"]] = fl

        levels: list[dict] = []
        for t in sizing_tickers:
            if t in real_levels:
                levels.append({"ticker": t, **real_levels[t]})
            elif t in fallback_map:
                levels.append(fallback_map[t])
                estimated_tickers.append(t)
            else:
                estimated_tickers.append(t)

        remaining_capital = swing_capital
        for level in levels:
            sizing = position_sizing_advice(
                capital=swing_capital,
                support=level.get("support"),
                resistance=level.get("resistance"),
                risk_pct=swing_risk_fraction,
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
            max_position_dollars = swing_capital * 0.15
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
    # Tiered footnote based on data quality
    _base_note = "*Positions are based on your watchlist. Each position is capped at 15% of your capital."
    if not estimated_tickers:
        sizing_footnote = _base_note
    elif len(estimated_tickers) == len(sizing_tickers):
        sizing_footnote = f"{_base_note} Limited levels at this time. Please verify your charts before entry."
    else:
        sizing_footnote = f"{_base_note} Levels for {', '.join(estimated_tickers)} are limited. Please verify your charts before entry."
    watchlist_enabled = bool(swing_list)
    sizing_enabled = bool(sizing_rows)
    return {
        "swing_as_of": snapshot.get("as_of_et"),
        "swing_watchlist_enabled": watchlist_enabled,
        "swing_watchlist_updates": watchlist_updates,
        "swing_ai_enabled": True,
        "swing_ai_items": [],
        "swing_sizing_enabled": sizing_enabled,
        "swing_sizing_rows": sizing_rows,
        "swing_sizing_footnote": sizing_footnote,
        "swing_has_watchlist": watchlist_enabled,
        "swing_closed_notice": None,
    }


def _long_section_context(options_list, swing_list, long_list, capital_value, risk_fraction, wealth_profile: Optional[str], force: bool = False):
    prefs = current_user.preferences
    portfolio_capital = prefs.portfolio_capital if prefs else None
    snapshot = investments_desk_snapshot(
        force=force,
        watchlist=long_list,
        portfolio_capital=portfolio_capital,
        risk_appetite=(prefs.risk_appetite if prefs else None),
        wealth_profile=wealth_profile,
        cache_only=False,
    )
    allocation_rows = []
    holdings_for_alloc = [ticker for ticker in (long_list or []) if ticker][:8]
    if holdings_for_alloc:
        equal_allocation_pct = round(100 / len(holdings_for_alloc), 1)
        for ticker in holdings_for_alloc:
            allocation_amount = None
            if isinstance(portfolio_capital, (int, float)):
                allocation_amount = round(portfolio_capital * (equal_allocation_pct / 100), 0)
            allocation_rows.append(
                {
                    "ticker": ticker.upper(),
                    "allocation_pct": equal_allocation_pct,
                    "allocation_amount": allocation_amount,
                }
            )
    # Footnote only when holdings data is incomplete (missing note)
    holdings_list = snapshot.get("holdings") or []
    incomplete_tickers = [
        h["ticker"]
        for h in holdings_list
        if isinstance(h, dict) and h.get("ticker") and not h.get("note")
    ]
    if not incomplete_tickers:
        holdings_footnote = ""
    elif len(incomplete_tickers) == len(holdings_list):
        holdings_footnote = "*Limited details at this time. Please verify your charts before entry."
    else:
        holdings_footnote = f"*Details for {', '.join(incomplete_tickers)} are limited. Please verify your charts before entry."

    return {
        "investments_as_of": snapshot.get("as_of_et"),
        "investments_market": snapshot.get("market_snapshot") or {},
        "investments_holdings": holdings_list,
        "investments_allocation": snapshot.get("allocation") or {},
        "investments_allocation_rows": allocation_rows,
        "investments_has_holdings": bool(long_list),
        "wealth_profile": wealth_profile,
        "investments_closed_notice": None,
        "portfolio_capital": portfolio_capital,
        "investments_holdings_footnote": holdings_footnote,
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
    # Default $1,000 capital for foundation beginners so allocations calculate
    if wealth_profile == "foundation" and prefs is not None and prefs.portfolio_capital is None:
        prefs.portfolio_capital = 1000.0
        db.session.add(prefs)
        db.session.commit()
    if request.method == "POST":
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        form_id = request.form.get("form_id", "options")
        query_args = {}
        if form_id == "options":
            capital_input = request.form.get("capital", "").strip()
            risk_input = request.form.get("risk_pct", "").strip()
            if capital_input:
                query_args["capital"] = capital_input
            if risk_input:
                query_args["risk_pct"] = risk_input
        elif form_id == "swing":
            mode = request.form.get("update_mode", "custom")
            if mode == "ai":
                swing_input = request.form.get("ai_value", "")
            else:
                swing_input = request.form.get("swing_watchlist", "")
            swing_form, rejected = _normalize_and_validate_watchlist(swing_input)
            if swing_form:
                truncated = []
                swing_limit = 5 if not _is_premium_user() else 10
                if len(swing_form) > swing_limit:
                    truncated = swing_form[swing_limit:]
                    swing_form = swing_form[:swing_limit]
                if prefs is None:
                    prefs = Preference(user=current_user)
                prefs.swing_watchlist = ",".join(swing_form)
                db.session.add(prefs)
                db.session.commit()
                if is_ajax:
                    resp: dict = {"watchlist": prefs.swing_watchlist}
                    if rejected:
                        resp["rejected"] = rejected
                    if truncated:
                        resp["truncated"] = truncated
                        resp["limit_note"] = f"Free tier allows max {swing_limit} in Swings. Saved the first {swing_limit}. Go premium for more."
                    return jsonify(resp)
                if truncated:
                    flash(f"Free tier allows max {swing_limit} tickers in Swings. Saved the first {swing_limit}. Go premium for more.", "info")
                else:
                    flash("Swing watchlist saved.", "success")
        elif form_id == "swing_settings":
            capital_input = request.form.get("swing_capital", "").strip()
            risk_level = request.form.get("swing_risk_level", "").strip()
            capital_value = _parse_capital_input(capital_input)
            if prefs is None:
                prefs = Preference(user=current_user)
            if capital_value is not None:
                prefs.swing_capital = capital_value
            if risk_level:
                prefs.swing_risk_level = risk_level
            db.session.add(prefs)
            db.session.commit()
            if not is_ajax:
                flash("Swing settings updated.", "success")
        elif form_id == "portfolio_settings":
            capital_input = request.form.get("portfolio_capital", "").strip()
            risk_input = request.form.get("risk_appetite", "").strip()
            capital_value = _parse_capital_input(capital_input)
            if prefs is None:
                prefs = Preference(user=current_user)
            if capital_value is not None:
                prefs.portfolio_capital = capital_value
            if risk_input:
                prefs.risk_appetite = risk_input
            db.session.add(prefs)
            db.session.commit()
            if not is_ajax:
                flash("Portfolio settings updated.", "success")
        elif form_id == "long":
            mode = request.form.get("update_mode", "custom")
            if mode == "ai":
                long_input = request.form.get("ai_value", "")
            else:
                long_input = request.form.get("long_watchlist", "")
            long_form, rejected = _normalize_and_validate_watchlist(long_input)
            if long_form:
                truncated = []
                long_limit = 6 if not _is_premium_user() else 12
                if len(long_form) > long_limit:
                    truncated = long_form[long_limit:]
                    long_form = long_form[:long_limit]
                if prefs is None:
                    prefs = Preference(user=current_user)
                prefs.long_watchlist = ",".join(long_form)
                db.session.add(prefs)
                db.session.commit()
                if is_ajax:
                    resp = {"watchlist": prefs.long_watchlist}
                    if rejected:
                        resp["rejected"] = rejected
                    if truncated:
                        resp["truncated"] = truncated
                        resp["limit_note"] = f"Free tier allows max {long_limit} in Investments. Saved the first {long_limit}. Go premium for more."
                    return jsonify(resp)
                if truncated:
                    flash(f"Free tier allows max {long_limit} tickers in Investments. Saved the first {long_limit}. Go premium for more.", "info")
                else:
                    flash("Long-term watchlist saved.", "success")
        if is_ajax:
            return jsonify({"ok": True})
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
    swing_ai_rationale = lists.get("swing_ai_rationale")
    swing_ai_time = lists.get("swing_ai_time")
    long_ai_time = lists.get("long_ai_time")

    foundation_disclosures = None
    if wealth_profile == "foundation":
        disclosures = notable_disclosures(limit=5)
        if disclosures.get("items"):
            foundation_disclosures = disclosures

    # Wearable edge state nudge (Controlled / Guard Mode)
    wearable_nudge = None
    try:
        user_prefs = current_user.preferences
        if user_prefs and getattr(user_prefs, "wearable_nudges_enabled", True):
            from app.wearables.vitality import get_today_edge
            _edge = get_today_edge(current_user)
            if _edge and _edge.get("tier") in ("recovery", "conserve"):
                wearable_nudge = {
                    "state": _edge["state"],
                    "color": _edge["color"],
                    "message": "Today's edge is patience. Consider bookmarking ideas for a Peak Execution day.",
                }
    except Exception:
        pass

    capital_value, risk_pct_value, _ = _capital_and_risk_from_request()
    portfolio_capital = prefs.portfolio_capital if prefs else None
    risk_appetite = (prefs.risk_appetite or "").strip() if prefs else ""
    swing_capital = prefs.swing_capital if prefs else None
    swing_risk_level = (prefs.swing_risk_level or "").strip() if prefs else ""
    show_portfolio_strip = bool(long_list or portfolio_capital or risk_appetite)
    show_swing_strip = bool(swing_list or swing_capital or swing_risk_level)

    now = datetime.now(ET_ZONE)
    is_weekday = now.weekday() < 5
    is_market_open = (
        is_weekday
        and (now.hour > 9 or (now.hour == 9 and now.minute >= 30))
        and (now.hour < 16 or (now.hour == 16 and now.minute == 0))
    )
    options_cache_ttl = _env_int(
        "OPTIONS_DESK_CACHE" if is_market_open else "OPTIONS_DESK_CACHE_AFTER_HOURS",
        90,
    )
    swing_cache_ttl = _env_int("SWING_DESK_CACHE", 900)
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
        swing_ai_cache_stale=lists.get("swing_ai_cache_stale", False),
        long_ai_cache_stale=lists.get("long_ai_cache_stale", False),
        swing_ai_rationale=swing_ai_rationale,
        long_ai_rationale=long_ai_rationale,
        portfolio_capital=portfolio_capital,
        risk_appetite=risk_appetite,
        show_portfolio_strip=show_portfolio_strip,
        swing_capital=swing_capital,
        swing_risk_level=swing_risk_level,
        show_swing_strip=show_swing_strip,
        wealth_profile=wealth_profile,
        first_visit_wealth=first_visit_wealth,
        foundation_disclosures=foundation_disclosures,
        wearable_nudge=wearable_nudge,
        is_premium=_is_premium_user(),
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
    force_refresh = request.args.get("force") == "1"

    options_list = lists["options"]
    swing_list = lists["swing"]
    long_list = lists["long"]

    try:
        manual_refresh = request.args.get("manual_refresh") == "1"
        html = _render_section_fragment_html(
            section_id,
            options_list,
            swing_list,
            long_list,
            capital_value,
            risk_fraction,
            wealth_profile,
            force_refresh=force_refresh,
            manual_refresh=manual_refresh,
        )
        return html
    except ValueError:
        return jsonify({"error": "Unknown section"}), 404
    except Exception:
        raise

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
