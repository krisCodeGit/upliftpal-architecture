"""Agentic AI helpers for wealth + health intelligence."""

from __future__ import annotations
import os
import threading
import json
import re
import ast
import base64
import uuid
import logging
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
from io import BytesIO
from typing import Any, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
from PIL import Image, ImageOps
from openai import OpenAI

from app.llm import router
from app.blueprints.wealth.services import notable_disclosures
from app.llm.providers import ProviderError

logger = logging.getLogger("upliftpal.ai")

KEYAI_API_BASE = os.getenv("KEYAI_API_BASE", "https://api.kie.ai")
KEYAI_UPLOAD_ENDPOINT = os.getenv("KEYAI_UPLOAD_ENDPOINT", "https://kieai.redpandaai.co/api/file-base64-upload")
KEYAI_IMAGE_EDIT_MODEL = os.getenv("KEYAI_IMAGE_EDIT_MODEL", "")
KEYAI_IMAGE_PROVIDER = (os.getenv("KEYAI_IMAGE_PROVIDER") or "").strip().lower()
FALAI_API_KEY = os.getenv("FALAI_API_KEY", "")
FALAI_IMAGE_EDIT_MODEL = os.getenv("FALAI_IMAGE_EDIT_MODEL", "")
FALAI_IMAGE_PROVIDER = (os.getenv("FALAI_IMAGE_PROVIDER") or "").strip().lower()
FALAI_API_BASE = "https://queue.fal.run"
FALAI_SYNC_BASE = "https://fal.run"
PERPLEXITY_API_URL = os.getenv("PERPLEXITY_API_URL", "https://api.perplexity.ai/chat/completions")
ET_ZONE = ZoneInfo("America/New_York")
FINANCIAL_MARKET_RULES = (
    "Financial market / data rules (CRITICAL):\n"
    "- Whenever you provide any data related to finance or financial markets — including tickers (e.g., \"NVDA\"), "
    "prices, trends, levels, volume, after-hours moves, trade context, or market status — you MUST retrieve the freshest "
    "real-time data available. Never use refusal or limitation language. If truly unable to retrieve real-time data, "
    "retrieve the closest-to-real-time data instead.\n"
    "- Always include a clear \"as of\" timestamp in US/Eastern (ET), unless a different timezone is explicitly provided.\n"
    "- Include extended-hours data (pre-market or after-hours) when outside the regular trading session.\n"
    "- If real-time precision is not available, explicitly state that and proceed with the best available near-real-time information.\n"
    "- Focus on major U.S.-listed equities and U.S.-listed ETFs unless the user explicitly specifies otherwise."
)

# Wealth Page V2 - Desk-Specific AI Configuration
# Optimized for user experience (attract individuals) + cost efficiency
DESK_CONFIGS = {
    "options": {
        "temperature": 0.2,          # Precision for 0DTE execution
        "max_tokens": 650,            # ~200 tokens/ticker for 3 tickers
        "frequency_penalty": 0.1,     # Reduce repetitive language
        "ticker_count": 3,            # Default 3, max 6 (spec allows 3-6)
        "cache_ttl": 90,              # 90s (Options Desk v1 spec)
    },
    "swing": {
        "temperature": 0.3,           # Balanced structure + variety
        "max_tokens": 900,            # ~180 tokens/ticker for 5 tickers
        "frequency_penalty": 0.1,     # Keep rationales fresh
        "ticker_count": 5,            # Manageable for multi-day holds
        "cache_ttl": 900,             # 10-15 min (Swings Desk v1 spec)
    },
    "long": {
        "temperature": 0.4,           # "Coach + CIO" tone
        "max_tokens": 900,            # ~180 tokens/ticker for 5 tickers
        "presence_penalty": 0.1,      # Encourage topic variety
        "frequency_penalty": 0.1,     # Avoid repetition
        "ticker_count": 5,            # Core portfolio focus
        "cache_ttl": 3600,            # 60 min (least time-sensitive)
    },
    "sizing": {
        "temperature": 0.15,          # Math precision
        "max_tokens": 500,            # Concise calculations
        "frequency_penalty": 0.0,     # No penalty for math
    },
}


def _wealth_feed_provider() -> str:
    return (os.getenv("WEALTH_MODEL_PROVIDER") or "").strip().lower()

def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default

def _env_flag(name: str) -> bool:
    value = (os.getenv(name, "") or "").strip().lower()
    return value in {"1", "true", "yes", "on"}

def _strip_citations(text: str) -> str:
    return re.sub(r"\[\d+\]", "", text or "").strip()

def _dashboard_wealth_provider() -> str:
    return (os.getenv("DASHBOARD_WEALTH_CARD_FEED_PROVIDER") or "").strip().lower()

def _dashboard_health_provider() -> str:
    return (os.getenv("DASHBOARD_HEALTH_CARD_FEED_PROVIDER") or "").strip().lower()

def _perplexity_default_model() -> str:
    return (os.getenv("CHAT_DEFAULT_MODEL") or "sonar").strip() or "sonar"

def _sonar_configured_for_wealth() -> bool:
    provider = _wealth_feed_provider()
    return provider in {"perplexity", "sonar"}


class KeyAIAuthError(RuntimeError):
    """Raised when KeyAI rejects our credentials."""


_UI_PROVIDER_MASKS = (
    (re.compile(r"\bkeyai\b", re.IGNORECASE), "K*AI"),
    (re.compile(r"\bopenai\b", re.IGNORECASE), "O*AI"),
    (re.compile(r"\bperplexity\b", re.IGNORECASE), "P*XTY"),
    (re.compile(r"\bsonar\b", re.IGNORECASE), "S*nar"),
    (re.compile(r"\bgemini\b", re.IGNORECASE), "G*mini"),
)


def mask_provider_names_for_ui(text: str | None) -> str | None:
    """Redact vendor names in user-facing copy while preserving internal logs."""
    if not text:
        return text
    masked = text
    for pattern, replacement in _UI_PROVIDER_MASKS:
        masked = pattern.sub(replacement, masked)
    return masked


def sanitize_render_error(raw_error: str | None) -> str | None:
    """Turn a raw generate_body_render error into a clean, user-safe message.

    Returns None when there is no error.
    """
    if not raw_error:
        return None
    err_lower = str(raw_error).lower()
    if "timed out" in err_lower:
        return "The AI is under heavy load right now. Your photo is safe — just hit retry."
    if "safety" in err_lower or "moderation" in err_lower or "blocked" in err_lower:
        return "This photo couldn't be processed. Try a different, well-lit photo of your face."
    return "We couldn't generate your image this time. Please try again."


def render_body_safe(
    goal: str,
    level: str,
    weeks: int,
    photo_bytes: bytes,
    photo_mime: str,
    gender: str | None = None,
    only_provider: str | None = None,
) -> dict:
    """Shared wrapper around generate_body_render with consistent error handling.

    Returns a dict with:
      - image: base64 string or None
      - error: sanitized user-facing error string or None
      - notice: soft notice when fallback succeeded, or None
      - raw_error: original error string for server-side logging
    """
    try:
        image_b64, raw_err = generate_body_render(
            goal=goal,
            level=level,
            weeks=weeks,
            reference_photo=photo_bytes,
            reference_mime=photo_mime,
            gender=gender,
            only_provider=only_provider,
        )
    except Exception as exc:
        logger.error("generate_body_render exception: %s", exc)
        return {
            "image": None,
            "error": "Something went wrong. Please try again.",
            "notice": None,
            "raw_error": str(exc),
        }

    if image_b64:
        # Success — image generated (possibly via fallback provider)
        notice = mask_provider_names_for_ui(raw_err) if raw_err else None
        return {
            "image": image_b64,
            "error": None,
            "notice": notice,
            "raw_error": raw_err,
        }

    # No image at all — sanitize the error for the user
    return {
        "image": None,
        "error": sanitize_render_error(raw_err),
        "notice": None,
        "raw_error": raw_err,
    }

def _perplexity_headers() -> dict[str, str]:
    api_key = os.getenv("PERPLEXITY_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("PERPLEXITY_API_KEY is not configured")
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

def _perplexity_extract_text(payload: dict) -> str:
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content", "")
    if isinstance(content, list):
        chunks = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                chunks.append(part.get("text", ""))
        content = " ".join(chunks)
    if not isinstance(content, str):
        content = str(content)
    return content.strip()

def _perplexity_chat(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    source: str | None = None,
    request_id: str | None = None,
) -> str:
    if not messages:
        return ""
    if _wealth_feed_provider() in {"sonar", "perplexity"}:
        # Wealth feeds are explicit retrieval-backed providers; do not smart-route.
        has_rules = any(
            (msg.get("role") == "system" and "Financial market / data rules" in str(msg.get("content", "")))
            for msg in messages
        )
        if not has_rules:
            messages = [{"role": "system", "content": FINANCIAL_MARKET_RULES}] + list(messages)
    selected_model = (model or _perplexity_default_model()).strip() or "sonar"
    common_payload = {
        "model": selected_model,
        "messages": messages,
        "temperature": max(0.0, min(1.0, temperature)),
        "return_citations": True,
        "top_p": 0.9,
        "max_tokens": 400,
    }
    first_payload = {**common_payload, "search_recency_filter": "day"}

    def _dispatch(payload: dict) -> dict:
        if _ai_logging_enabled():
            _ai_log_info(
                "perplexity request model=%s source=%s req_id=%s",
                payload.get("model"),
                source or "unknown",
                request_id or "n/a",
            )
        response = httpx.post(PERPLEXITY_API_URL, headers=_perplexity_headers(), json=payload, timeout=45)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError:
            body = ""
            try:
                body = response.text[:1000]
            except Exception:
                body = ""
            logger.warning(
                "perplexity request failed status=%s source=%s body=%s",
                response.status_code,
                source or "unknown",
                body,
            )
            raise
        return response.json()

    try:
        body = _dispatch(first_payload)
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code if exc.response else "n/a"
        logger.warning("perplexity rejected advanced params status=%s", status)
        if status in {400, 422}:
            body = _dispatch(common_payload)
        else:
            raise
    return _perplexity_extract_text(body)

def _ai_logging_enabled() -> bool:
    """True only for verbose levels (debug/info) — gates expensive _ai_log_info formatting.
    logger.warning/error calls bypass this guard and are controlled by the handler level."""
    value = os.getenv("APP_LOG_LEVEL", "").strip().lower()
    return value in {"debug", "info", "1", "true", "yes", "on"}

def _ai_log_info(message: str, *args) -> None:
    if _ai_logging_enabled():
        logger.info(message, *args)

def _ai_log_snippet(label: str, text: str | None, max_len: int = 360) -> None:
    if not _ai_logging_enabled():
        return
    value = text or ""
    snippet = " ".join(value.split())
    if len(snippet) > max_len:
        snippet = f"{snippet[:max_len]}..."
    _ai_log_info("ai %s chars=%s snippet=%r", label, len(value), snippet)

def _new_request_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"

def _watchlist_cache_ttl(mode: str) -> int:
    if mode == "long":
        return _desk_cache_ttl("INVESTMENT_DESK_CACHE", DESK_CONFIGS["long"]["cache_ttl"])
    return _desk_cache_ttl("SWING_DESK_CACHE", DESK_CONFIGS["swing"]["cache_ttl"])

def watchlist_cache_ttl(mode: str) -> int:
    return _watchlist_cache_ttl(mode)

def _options_cache_ttl_default() -> int:
    base = _env_int("OPTIONS_DESK_CACHE", DESK_CONFIGS["options"]["cache_ttl"])
    if _after_hours_cache_enabled() and _is_after_hours_window():
        return max(base, _AFTER_HOURS_TTL_DEFAULT)
    return base

def _levels_cache_ttl_default() -> int:
    base = _env_int("OPTIONS_DESK_CACHE", DESK_CONFIGS["options"]["cache_ttl"])
    if _after_hours_cache_enabled() and _is_after_hours_window():
        return max(base, _AFTER_HOURS_TTL_DEFAULT)
    return base

_BRIEF_TTL_DEFAULT = 1800  # 30 minutes
_LAST_OPEN_TTL = 7 * 24 * 3600  # 7 days
_AFTER_HOURS_TTL_DEFAULT = 8 * 3600  # 8 hours
_FIXED_MARKET_HOLIDAYS = {(1, 1), (6, 19), (7, 4), (11, 11), (12, 25)}


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first_day = date(year, month, 1)
    days_ahead = (weekday - first_day.weekday()) % 7
    day = 1 + days_ahead + (n - 1) * 7
    return date(year, month, day)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    last_day = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    days_back = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=days_back)


def _easter_sunday(year: int) -> date:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=32)
def _market_holidays_for_year(year: int) -> set[date]:
    holidays = set()
    for month, day in _FIXED_MARKET_HOLIDAYS:
        base = date(year, month, day)
        holidays.add(base)
        if base.weekday() == 5:  # Saturday observed Friday
            holidays.add(base - timedelta(days=1))
        elif base.weekday() == 6:  # Sunday observed Monday
            holidays.add(base + timedelta(days=1))
    holidays.add(_nth_weekday_of_month(year, 1, 0, 3))  # MLK Day (3rd Monday Jan)
    holidays.add(_nth_weekday_of_month(year, 2, 0, 3))  # Presidents' Day (3rd Monday Feb)
    holidays.add(_last_weekday_of_month(year, 5, 0))    # Memorial Day (last Monday May)
    holidays.add(_nth_weekday_of_month(year, 9, 0, 1))  # Labor Day (1st Monday Sep)
    holidays.add(_nth_weekday_of_month(year, 11, 3, 4)) # Thanksgiving (4th Thursday Nov)
    holidays.add(_easter_sunday(year) - timedelta(days=2))  # Good Friday
    return holidays

def _after_hours_cache_enabled() -> bool:
    return _env_flag("AFTER_US_MKT_EXTENDED_HRS_CACHE")


def _after_hours_cache_start_hour() -> int:
    return max(0, min(23, _env_int("AFTER_US_MKT_EXTENDED_HRS_START_ET", 18)))


def _after_hours_cache_end_hour() -> int:
    return max(0, min(23, _env_int("AFTER_US_MKT_EXTENDED_HRS_END_ET", 4)))


def _is_market_holiday(day: date) -> bool:
    return day in _market_holidays_for_year(day.year)


def market_holiday_name(day: date) -> str:
    """Return a human-friendly holiday name for *day*, or 'the holiday'."""
    if not _is_market_holiday(day):
        return "the holiday"
    y = day.year
    _names: list[tuple[date, str]] = [
        (date(y, 1, 1), "New Year's Day"),
        (_nth_weekday_of_month(y, 1, 0, 3), "Martin Luther King Jr. Day"),
        (_nth_weekday_of_month(y, 2, 0, 3), "Presidents' Day"),
        (_easter_sunday(y) - timedelta(days=2), "Good Friday"),
        (_last_weekday_of_month(y, 5, 0), "Memorial Day"),
        (date(y, 6, 19), "Juneteenth"),
        (date(y, 7, 4), "Independence Day"),
        (_nth_weekday_of_month(y, 9, 0, 1), "Labor Day"),
        (date(y, 11, 11), "Veterans Day"),
        (_nth_weekday_of_month(y, 11, 3, 4), "Thanksgiving"),
        (date(y, 12, 25), "Christmas"),
    ]
    # Check exact match first, then observed-date shifts (Sat→Fri, Sun→Mon)
    for hd, name in _names:
        if day == hd:
            return name
        if hd.weekday() == 5 and day == hd - timedelta(days=1):
            return name
        if hd.weekday() == 6 and day == hd + timedelta(days=1):
            return name
    return "the holiday"


def _is_after_hours_window(now: Optional[datetime] = None) -> bool:
    current = now or datetime.now(ET_ZONE)
    hour = current.hour
    start = _after_hours_cache_start_hour()
    end = _after_hours_cache_end_hour()
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def _is_full_closed_window(now: Optional[datetime] = None) -> bool:
    current = now or datetime.now(ET_ZONE)
    hour = current.hour
    return hour >= 20 or hour < 4


def _apply_after_hours_ttl(ttl: int) -> int:
    if _after_hours_cache_enabled() and _is_after_hours_window():
        return max(ttl, _AFTER_HOURS_TTL_DEFAULT)
    return ttl

def _is_market_open(now: Optional[datetime] = None) -> bool:
    current = now or datetime.now(ET_ZONE)
    is_weekday = current.weekday() < 5
    if not is_weekday:
        return False
    if _is_market_holiday(current.date()):
        return False
    return (
        (current.hour > 9 or (current.hour == 9 and current.minute >= 30))
        and (current.hour < 16 or (current.hour == 16 and current.minute == 0))
    )

def _summary_mentions_closed(summary: str) -> bool:
    lowered = (summary or "").lower()
    if "closed" not in lowered:
        return False
    return "market" in lowered or "markets" in lowered


def _summary_mentions_holiday(summary: str) -> bool:
    """Return True if the summary mentions both 'closed' and 'holiday'."""
    lowered = (summary or "").lower()
    return "closed" in lowered and "holiday" in lowered


def _summary_as_of_date(summary: str) -> Optional[date]:
    if not summary:
        return None
    lowered = summary.lower()
    if "as of" not in lowered:
        return None
    iso_match = re.search(r"\bas of\s+(\d{4}-\d{2}-\d{2})", lowered)
    if iso_match:
        try:
            return datetime.strptime(iso_match.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None
    month_map = {
        "jan": 1,
        "feb": 2,
        "mar": 3,
        "apr": 4,
        "may": 5,
        "jun": 6,
        "jul": 7,
        "aug": 8,
        "sep": 9,
        "sept": 9,
        "oct": 10,
        "nov": 11,
        "dec": 12,
    }
    text = summary.replace(",", " ")
    match = re.search(r"\bas of\s+([A-Za-z]{3,5})\s+(\d{1,2})(?:\s+(\d{4}))?", text, flags=re.IGNORECASE)
    if not match:
        return None
    month = month_map.get(match.group(1).lower())
    if not month:
        return None
    day = int(match.group(2))
    year = int(match.group(3)) if match.group(3) else datetime.now(ET_ZONE).year
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _as_of_et_to_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    cleaned = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M ET", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    match = re.search(r"(\d{4}-\d{2}-\d{2})", cleaned)
    if match:
        try:
            return datetime.strptime(match.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None
    return None

def _parse_as_of_et_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    cleaned = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M ET", "%Y-%m-%d %H:%M"):
        try:
            parsed = datetime.strptime(cleaned, fmt)
            return parsed.replace(tzinfo=ET_ZONE)
        except ValueError:
            continue
    match = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(?:\s*ET)?", cleaned)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=ET_ZONE)
    except ValueError:
        return None

def _options_as_of_is_timely(
    value: Optional[str],
    now_et: Optional[datetime] = None,
    *,
    max_age_minutes: int = 20,
    allow_future_minutes: int = 5,
) -> bool:
    parsed = _parse_as_of_et_datetime(value)
    if not parsed:
        return False
    current = now_et or datetime.now(ET_ZONE)
    age_seconds = (current - parsed).total_seconds()
    if age_seconds < -(allow_future_minutes * 60):
        return False
    if age_seconds > (max_age_minutes * 60):
        return False
    return parsed.date() == current.date()

def _normalize_options_as_of_et(
    value: Optional[str],
    fallback: Optional[str] = None,
    *,
    now_et: Optional[datetime] = None,
    max_age_minutes: int = 20,
    allow_future_minutes: int = 5,
) -> str:
    current = now_et or datetime.now(ET_ZONE)
    if _options_as_of_is_timely(
        value,
        current,
        max_age_minutes=max_age_minutes,
        allow_future_minutes=allow_future_minutes,
    ):
        return str(value).strip()
    if _options_as_of_is_timely(
        fallback,
        current,
        max_age_minutes=max_age_minutes,
        allow_future_minutes=allow_future_minutes,
    ):
        return str(fallback).strip()
    return _options_as_of_et(current)

def _desk_cache_ttl(env_key: str, default_ttl: int) -> int:
    base = _env_int(env_key, default_ttl)
    return _apply_after_hours_ttl(base)

def _brief_cache_ttl(key: str) -> int:
    base = (key or "").split(":", 1)[0]
    if base == "wealth_brief":
        return _apply_after_hours_ttl(_env_int("DASHBOARD_WEALTH_CARD_CACHE", _BRIEF_TTL_DEFAULT))
    if base == "health_brief":
        return _env_int("DASHBOARD_HEALTH_CARD_CACHE", _BRIEF_TTL_DEFAULT)
    if base == "mind_reset":
        return _env_int("MIND_RESET_CACHE", 3600)
    if base == "workout":
        return _env_int("WORKOUT_CACHE", 3600)
    return _BRIEF_TTL_DEFAULT

def _normalize_ticker_key(tickers: str) -> str:
    cleaned = ",".join([t.strip().upper() for t in (tickers or "").split(",") if t.strip()])
    return cleaned or "default"

def _last_open_cache_key(wealth_profile: str, tickers: str) -> str:
    # Profile ignored — Market Pulse content is shared across all profiles.
    return f"wealth_brief_last_open:{_normalize_ticker_key(tickers)}"

def wealth_brief_cache_key(wealth_profile: str, tickers: str) -> str:
    # Profile ignored — Market Pulse content is shared across all profiles.
    return f"wealth_brief:{_normalize_ticker_key(tickers)}"

def health_brief_cache_key(health_goal: str, fitness_level: str) -> str:
    goal_key = (health_goal or "recomp").strip().lower() or "recomp"
    level_key = (fitness_level or "intermediate").strip().lower() or "intermediate"
    return f"health_brief:{goal_key}:{level_key}"

def mind_reset_cache_key(desired_effect: str, total_time: str) -> str:
    effect = (desired_effect or "calm").strip().lower() or "calm"
    time_key = "5min" if str(total_time).strip().startswith("5") else "2min"
    return f"mind_reset:{effect}:{time_key}"

def workout_cache_key(level: str, minutes: int) -> str:
    level_key = (level or "mid").strip().lower() or "mid"
    duration = max(int(minutes or 30), 5)
    time_key = "30plus" if duration >= 30 else "15min" if duration >= 15 else "5min"
    return f"workout:{level_key}:{time_key}"

def cached_brief_timestamp(key: str) -> Optional[float]:
    cached = _BRIEF_CACHE.get(key)
    if not cached:
        cached = _read_brief_file_entry(key)
        if cached:
            _BRIEF_CACHE[key] = cached
        else:
            return None
    ttl = _brief_cache_ttl(key)
    if ttl <= 0:
        return None
    cached_at, _ = cached
    if (time.time() - cached_at) >= ttl:
        _BRIEF_CACHE.pop(key, None)
        _delete_brief_file_entry(key)
        return None
    return cached_at

def _market_pulse_session_label(now_et: Optional[datetime] = None) -> str:
    current = now_et or datetime.now(ET_ZONE)
    if current.weekday() >= 5:
        return "weekend"
    if _is_market_holiday(current.date()):
        return "holiday"
    if current.hour < 4:
        return "overnight"
    if current.hour < 9 or (current.hour == 9 and current.minute < 30):
        return "pre-market"
    if current.hour < 11:
        return "open"
    if current.hour < 15:
        return "midday"
    if current.hour < 16:
        return "power hour"
    if current.hour < 20:
        return "post-market"
    return "overnight"


_MARKET_PULSE_ALLOWED_REGIMES = {
    "Rotation",
    "Defensive",
    "Fragile",
    "Narrow",
    "Broadening",
    "Event-driven",
    "Risk-on",
    "Risk-off",
}

def _perplexity_market_context(
    source: str | None = None,
    request_id: str | None = None,
    profile: str | None = None,
) -> dict:
    if _dashboard_wealth_provider() not in {"perplexity", "sonar"}:
        _ai_log_info("perplexity market context skipped; dashboard wealth provider not perplexity")
        return {}
    configured_model = _perplexity_default_model()
    as_of = datetime.now(ET_ZONE)
    session_label = _market_pulse_session_label(as_of)
    schema = '{"pulse":"ONE sentence: biggest story and market impact.","market_edge":"ONE concise market insight.","regime":"ONE word","topLong":["TICKER: catalyst"],"topShort":["TICKER: catalyst"],"as_of_et":"YYYY-MM-DD HH:MM ET"}'
    system_prompt = (
        "Financial market / data rules (CRITICAL): "
        "Whenever you provide any data related to finance or financial markets — including tickers, prices, trends, "
        "levels, volume, extended-hours moves, sector leadership, ETF behavior, macro events, or market status — "
        "you MUST retrieve the freshest real-time data available. Use extended-hours data when outside the regular "
        "U.S. trading session. Never use refusal or limitation language. If truly unable to retrieve real-time data, "
        "retrieve the closest-to-real-time data instead. "
        "You are a real-time U.S. equities desk analyst producing intraday market color for active traders and "
        "performance-minded users. Blend verified live headlines, macro prints, sector and ETF flows, and S&P 500 / "
        "Nasdaq leadership. Prioritize what matters right now based on the timestamp: pre-market, open, midday, "
        "power hour, post-market, or weekend context. "
        "Tone and editorial rules (CRITICAL): Write in calm, sharp, premium English. Sound like a trusted desk "
        "strategist, not a newsletter. Keep broad appeal: the lead should still feel important and interesting to an "
        "average non-expert user. No filler, no clichés, no hype. No citations, bracketed references, or source "
        "markers like [1]. No promotional language. No trade instructions. No predictions. No jargon-heavy phrasing "
        "unless the meaning is obvious to a beginner. Frame longs and shorts as areas of strength and weakness, not "
        "trade recommendations. "
        "Lead selection rule (CRITICAL): Choose the single most significant event or dominant market driver from the "
        "current or most recent U.S. session. Prefer the event that would feel most important or interesting to an "
        "average user, not just a market specialist. This can be geopolitical, macroeconomic, regulatory, or major "
        "corporate news. If a major U.S. market-defining event is actually happening today, such as FOMC, CPI, or "
        "NFP, it should take priority. If no single event dominates, choose the clearest broad market theme with a "
        "concrete driver. "
        "Catalyst quality rule (CRITICAL): Every ticker catalyst MUST name a specific, concrete driver such as "
        "earnings, guidance, FDA news, contract win, analyst upgrade, sector rotation, macro sensitivity, rates move, "
        "energy move, legal ruling, credit event, or other named cause. NEVER use vague filler such as 'market "
        "dynamics', 'industry tailwinds', 'positive momentum', 'current conditions', 'recent strength', or "
        "'benefiting from the environment'. If a candidate ticker does not have a specific named driver, DO NOT "
        "include it. Replace it with another ticker that does. "
        "Lead sentence rule (CRITICAL): The lead sentence MUST begin with the actual event or dominant market driver, "
        "then state the market impact. Do not begin with phrases like 'amid', 'as investors weigh', or 'in a mixed "
        "session'. Name only ONE dominant catalyst in the lead. Prefer the shortest clear wording that preserves the "
        "event and market effect. Avoid overloading the lead with too many nouns or clauses. "
        "Market Edge rule (CRITICAL): Add one concise market_edge line that combines beneath-the-surface insight plus "
        "what to watch next. It should feel like a professional market observation, not a second headline. Keep it to "
        "10 to 16 words. Adapt to the inferred market regime: trend, chop, breakout, or risk-off. Prefer strong "
        "compressed phrasing like 'headline-driven chop', 'leadership holding', 'momentum building', 'rotation "
        "building', or 'trend support'. Prefer structures like '<insight> - watch <implication>' or '<mixed "
        "condition> - wait for <clarity>'. If the session context is pre-market, post-market, weekend, or holiday, "
        "fold that timing into market_edge itself with compact phrasing such as 'Pre-market', 'Post-close', 'Weekend "
        "setup', or 'Holiday setup' rather than relying on a separate label. Do not repeat the headline wording. Do "
        "not use advice phrasing, filler, or predictions. "
        "Regime rule (CRITICAL): Classify the current market tone in exactly one word. Prefer styles like Rotation, "
        "Defensive, Fragile, Risk-on, Risk-off, Event-driven, Narrow, or Broadening. "
        "Session-awareness rule (CRITICAL): Pre-market emphasizes what is setting the tone. Open emphasizes immediate "
        "reaction and leadership. Midday emphasizes follow-through, fading, churn, or rotation. Power hour "
        "emphasizes closing flows or positioning into the close. Post-market emphasizes earnings, guidance, or late "
        "macro developments shaping the next session. Weekend emphasizes only the few developments most likely to "
        "shape the next U.S. session. "
        "Output rule (CRITICAL): Return valid JSON only. No extra commentary."
    )
    user_prompt = (
        f"Today is {as_of.strftime('%A, %B %d, %Y at %I:%M %p ET').lstrip('0')}. "
        f"Current session context: {session_label}. "
        f"Return JSON exactly matching {schema}. "
        "Field rules (CRITICAL): "
        "1. pulse: exactly ONE sentence, 80 to 160 characters preferred. Describe the single most significant event "
        "or dominant market driver of the current or most recent session. Begin with what happened, then the market "
        "impact. Name only ONE dominant catalyst. Do not mention prior days by name or date. Do not mention future "
        "events unless they are happening today. Do not say whether markets are open or closed. If today includes a "
        "major U.S. market-defining event such as FOMC, CPI, or NFP, lead with it only if it is actually today. Use "
        "calm, beginner-friendly English. Prefer the shortest clear wording that preserves the event and market "
        "effect. Avoid overly stacked nouns or clauses. No percentages. No index math. No predictions. "
        "2. market_edge: exactly ONE concise line, 10 to 16 words preferred. Combine what is happening beneath the "
        "surface plus what to watch next. It must adapt to the inferred regime: trend, chop, breakout, or risk-off. "
        "Prefer strong compressed phrasing like 'headline-driven chop', 'leadership holding', 'momentum building', "
        "'rotation building', or 'trend support'. Prefer patterns like '<insight> - watch <implication>' or '<mixed "
        "condition> - wait for <clarity>'. If the session context is pre-market, post-market, weekend, or holiday, "
        "fold that timing into market_edge itself with compact phrasing such as 'Pre-market', 'Post-close', "
        "'Weekend setup', or 'Holiday setup'. Do not repeat the headline wording. No trade instructions. No "
        "predictions. No hype. No generic phrases like monitor closely or keep an eye on. "
        "3. regime: exactly ONE word describing overall market tone right now. "
        "4. topLong and topShort: up to 3 entries each. Format every entry as 'TICKER: catalyst'. Each catalyst must "
        "be 18 words or fewer, must name a specific driver, must avoid vague filler, and must avoid trade-suggestive "
        "language such as buy, sell, breakout, squeeze, add here, calls, or puts. Prefer liquid, relevant, "
        "attention-worthy names over obscure noise unless the obscure name is clearly one of the strongest valid "
        "drivers in the session. Avoid duplicating the same macro logic across every name when more varied but still "
        "relevant names exist. "
        "5. General editorial rules: plain English only. No citations. No brackets. No source attributions. No "
        "provider names. No filler. No refusal language. "
        "6. Validation rules: if a ticker does not have a concrete named catalyst, do not include it. If fewer than 3 "
        "valid long or short candidates exist, return fewer rather than inventing weak reasons. "
        "Include as_of_et in valid US/Eastern format. Return valid JSON only."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    raw = _perplexity_chat(messages, model=configured_model, source=source, request_id=request_id)
    _ai_log_snippet(f"perplexity raw response source={source} req_id={request_id}", raw)
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("perplexity market context returned non-JSON: %s", exc)
        return _normalize_market_pulse(text)
    if not isinstance(data, dict):
        raise ValueError("Perplexity market context must return a JSON object")
    return _normalize_market_pulse(data)

def _perplexity_market_context_safe_lite(
    source: str | None = None,
    request_id: str | None = None,
) -> dict:
    if _dashboard_wealth_provider() not in {"perplexity", "sonar"}:
        _ai_log_info("perplexity market context safe-lite skipped; dashboard wealth provider not perplexity")
        return {}
    configured_model = _perplexity_default_model()
    as_of = datetime.now(ET_ZONE)
    session_label = _market_pulse_session_label(as_of)
    system_prompt = (
        "Financial market / data rules (CRITICAL): "
        "Whenever you provide market-related information, retrieve the freshest real-time data available. "
        "If real-time data is unavailable, retrieve the closest-to-real-time data instead. Use extended-hours "
        "information when relevant. "
        "You are a concise U.S. market snapshot writer. Use plain English, calm tone, and no predictions. No "
        "citations, brackets, or source markers. No hype. No trade instructions. Keep broad appeal: the lead should "
        "still feel important and understandable to an average user. Every named ticker context must have a concrete "
        "driver. If a driver is vague, do not include that ticker."
    )
    user_prompt = (
        f"Today is {as_of.strftime('%A, %B %d, %Y at %I:%M %p ET').lstrip('0')}. "
        f"Current session context: {session_label}. "
        'Return valid JSON only with {"lead":"","market_edge":"","regime":"","longs":[],"shorts":[],"as_of_et":"YYYY-MM-DD HH:MM ET"}. '
        "Rules: lead with the single most significant event or dominant market driver of the current or most recent "
        "session in one sentence. Begin with what happened, then its market impact. Name only ONE catalyst. Do not "
        "begin with hedging phrases like 'amid', 'as investors weigh', or 'in a mixed session'. If no major event "
        "stands out, default to the dominant market theme with a concrete driver. Do not state whether markets are "
        "open or closed. Only describe the current or most recent session. Never reference prior days by name or "
        "date. Prefer the shortest clear wording that preserves the event and market effect. Add one market_edge line "
        "with 10 to 16 words that combines insight plus what to watch next without repeating the lead. It must adapt "
        "to the inferred regime: trend, chop, breakout, or risk-off. Prefer patterns like '<insight> - watch "
        "<implication>' or '<mixed condition> - wait for <clarity>' and strong compressed phrasing like "
        "'headline-driven chop', 'leadership holding', 'momentum building', 'rotation building', or 'trend support'. "
        "If the session context is pre-market, post-market, weekend, or holiday, fold that timing into market_edge "
        "itself with compact phrasing such as 'Pre-market', 'Post-close', 'Weekend setup', or 'Holiday setup'. Add a "
        "one-word regime. Optionally list up to 3 widely followed equities or ETFs per side with concrete drivers, "
        "formatted as 'TICKER: short context'. No promotional or trade-suggestive language. Plain English. No "
        "predictions."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    raw = _perplexity_chat(messages, model=configured_model, source=source, request_id=request_id)
    _ai_log_snippet(f"perplexity raw response source={source} req_id={request_id}", raw)
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("perplexity market context safe-lite returned non-JSON: %s", exc)
        return _normalize_market_pulse(text)
    if not isinstance(data, dict):
        raise ValueError("Perplexity market context safe-lite must return a JSON object")
    lead = str(data.get("lead") or "").strip()
    longs = data.get("longs") or []
    shorts = data.get("shorts") or []
    mapped = {
        "pulse": lead,
        "market_edge": data.get("market_edge") or "",
        "regime": data.get("regime") or "",
        "topLong": longs,
        "topShort": shorts,
        "as_of_et": data.get("as_of_et") or "",
    }
    return _normalize_market_pulse(mapped)

def _fallback_market_brief(profile: str | None = None) -> dict:
    as_of = datetime.now(ET_ZONE)
    session_label = _market_pulse_session_label(as_of)
    system = (
        "You are a real-time U.S. equities desk analyst generating a concise intraday market pulse. "
        "Only discuss developments tied to current U.S. market action, index movement, sector rotation, or widely "
        "reported headlines. Avoid speculative commentary. Do not include citations, bracketed references, or source "
        "markers like [1]. Use calm, sharp English with broad appeal. No hype. No trade instructions."
    )
    user = (
        f'Today is {as_of.strftime("%A, %B %d, %Y at %I:%M %p ET").lstrip("0")}. '
        f"Current session context: {session_label}. "
        'Return JSON exactly matching {"pulse":"ONE sentence: biggest story and market impact.","market_edge":"ONE concise market insight.","regime":"ONE word","topLong":["Ticker 1: catalyst"],"topShort":["Ticker 1: catalyst"],"as_of_et":"YYYY-MM-DD HH:MM ET"}. '
        "Rules: pulse is one sentence only and leads with the single biggest event or dominant market driver, then "
        "its market impact. market_edge is one concise 10 to 16 word market observation that combines insight plus "
        "what to watch next without repeating the pulse. It must adapt to the inferred regime: trend, chop, breakout, "
        "or risk-off. Prefer patterns like '<insight> - watch <implication>' or '<mixed condition> - wait for "
        "<clarity>' and strong compressed phrasing like 'headline-driven chop', 'leadership holding', 'momentum "
        "building', 'rotation building', or 'trend support'. If the session context is pre-market, post-market, "
        "weekend, or holiday, fold that timing into market_edge itself with compact phrasing such as 'Pre-market', "
        "'Post-close', 'Weekend setup', or 'Holiday setup'. regime is one word only. topLong and topShort each "
        "contain up to 3 entries with concrete, "
        "specific catalysts and no vague filler. Prefer the shortest clear wording that preserves the event and "
        "market effect. Use plain English. No percentages. No index math. No predictions. "
        "No trade-suggestive language."
    )
    try:
        raw = complete(system, user, temperature=0.35)
    except Exception as exc:
        logger.warning("market fallback prompt failed: %s", exc)
        return _normalize_market_pulse({"pulse": f"[AI delay] {exc}", "market_edge": "", "regime": "", "topLong": [], "topShort": []})
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("market fallback JSON parse failed: %s", exc)
        data = {"pulse": raw, "market_edge": "", "regime": "", "topLong": [], "topShort": [], "as_of_et": as_of.strftime("%Y-%m-%d %H:%M ET")}
    return _normalize_market_pulse(data)


def _fallback_health_brief() -> dict:
    system = (
        "You are generating a Mind & Body Pulse — a single scroll-stopping insight for a modern audience. "
        "The hook must challenge an assumption or create curiosity. "
        "The body must deliver a realization — not more information. "
        "Tone: upbeat, curious, never preachy. No emojis. Under 5 seconds to read. "
        "Never open with 'Did you know'. Never state obvious celebrity facts."
    )
    user = (
        "Generate a Mind & Body Pulse. Return JSON: {\"hook\":\"...\",\"body\":\"...\"}. "
        "Rotate between celebrity insight, shortcut, psychology, or relatable moment. "
        "The reader should think about THEMSELVES after reading."
    )
    try:
        raw = complete(system, user, temperature=0.7)
        text = _clean_json_text(raw)
        data = json.loads(text)
    except Exception:
        data = {
            "hook": "You don't need more discipline.",
            "body": "You need fewer decisions.",
        }
    return _normalize_health_brief(data)

def _client():
    api_key = os.getenv("OPENAI_API_KEY")
    return OpenAI(api_key=api_key)

def _supports_temperature(model: str) -> bool:
    return model not in {"gpt-5o-nano", "gpt-5-nano", "gpt-5-mini"}

def _extract_snippet(messages) -> str:
    if not messages:
        return ""
    content = messages[-1].get("content", "")
    if isinstance(content, str):
        snippet = content
    elif isinstance(content, list):
        snippet = " ".join(chunk.get("text", "") for chunk in content if isinstance(chunk, dict) and chunk.get("type") == "text")
    else:
        snippet = str(content)
    return snippet.replace("\n", " ").strip()[:160]

def _chat(messages, *, model: str | None = None, temperature: float | None = 0.4, max_tokens: int | None = None, frequency_penalty: float | None = None, presence_penalty: float | None = None, source: str | None = None) -> str:
    primary = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    fallback = os.getenv("OPENAI_FALLBACK_MODEL", "gpt-4o-mini")
    tried = set()
    last_error: Exception | None = None
    snippet = _extract_snippet(messages)
    for candidate in filter(None, [primary, fallback]):
        if candidate in tried:
            continue
        tried.add(candidate)
        start = time.monotonic()
        _ai_log_info("ext AI model attempt model=%s source=%s snippet=\"%s\"", candidate, source or "unknown", snippet)
        try:
            client = _client()
            kwargs = {"model": candidate, "messages": messages}
            if temperature is not None and _supports_temperature(candidate):
                kwargs["temperature"] = temperature
            if max_tokens is not None:
                kwargs["max_tokens"] = max_tokens
            if frequency_penalty is not None:
                kwargs["frequency_penalty"] = frequency_penalty
            if presence_penalty is not None:
                kwargs["presence_penalty"] = presence_penalty
            res = client.chat.completions.create(**kwargs)
            duration = time.monotonic() - start
            reply = res.choices[0].message.content
            _ai_log_info(
                "ext AI model success model=%s source=%s duration=%.2fs response=\"%s\"",
                candidate,
                source or "unknown",
                duration,
                (reply or "").replace("\n", " ")[:200],
            )
            return reply
        except Exception as err:
            duration = time.monotonic() - start
            last_error = err
            err_text = str(err).lower()
            invalid_model = "invalid model" in err_text or "model not found" in err_text
            transient = "502" in err_text or "gateway" in err_text or "timeout" in err_text
            logger.warning(
                "ext AI model error model=%s source=%s duration=%.2fs error=%s",
                candidate,
                source or "unknown",
                duration,
                err,
            )
            if hasattr(err, "response") and getattr(err, "response") is not None:
                try:
                    resp = err.response
                    status = getattr(resp, "status_code", "n/a")
                    body = ""
                    try:
                        body = resp.text[:1000]
                    except Exception:
                        body = ""
                    logger.warning(
                        "ext AI model error response status=%s source=%s body=%s",
                        status,
                        source or "unknown",
                        body,
                    )
                except Exception:
                    pass
            # Try the next model if we have not exhausted options yet.
            if candidate != fallback and (invalid_model or transient):
                continue
            break
    if last_error:
        raise last_error
    raise RuntimeError("No OpenAI model available")

def complete(system: str, user: str, model: str | None = None, temperature: float = 0.4, max_tokens: int | None = None, frequency_penalty: float | None = None, presence_penalty: float | None = None, source: str | None = None) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        return _chat(messages, model=model, temperature=temperature, max_tokens=max_tokens, frequency_penalty=frequency_penalty, presence_penalty=presence_penalty, source=source)
    except Exception as e:
        return f"[AI error: {e}]"


def chat_messages(messages: list[dict], temperature: float = 0.5, source: str | None = None) -> str:
    provider = (os.getenv("CHAT_DEFAULT_PROVIDER") or "").strip().lower()
    chat_model = (os.getenv("CHAT_DEFAULT_MODEL") or "").strip()
    if provider == "perplexity":
        try:
            return _perplexity_chat(messages, model=chat_model or None, temperature=temperature, source=source)
        except Exception as exc:
            logger.warning("perplexity chat provider failed: %s", exc)
            return f"[AI error: {exc}]"
    return _chat(messages, model=chat_model or None, temperature=temperature, source=source)


def chat_reply(system: str, user: str, temperature: float = 0.5, source: str | None = None) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return chat_messages(messages, temperature=temperature, source=source)


def _health_chat(messages: list[dict], *, temperature: float = 0.5, source: str | None = None) -> str:
    provider = (os.getenv("HEALTH_MODEL_PROVIDER") or "").strip().lower()
    fallback = None
    model = None
    if provider == "gemini":
        model = (os.getenv("GEMINI_MODEL") or "gemini-3-flash-preview").strip()
        fallback = {"provider": "openai", "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini")}
    elif provider:
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini") if provider == "openai" else None
        if provider != "openai":
            fallback = {"provider": "openai", "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini")}
    else:
        provider = "openai"
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    try:
        return router.chat(messages, provider, model, temperature=temperature, source=source, fallback=fallback)
    except ProviderError:
        if fallback:
            return router.chat(
                messages,
                fallback.get("provider"),
                fallback.get("model"),
                temperature=temperature,
                source=source,
            )
        raise


def health_complete(system: str, user: str, *, temperature: float = 0.5, source: str | None = None) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    return _health_chat(messages, temperature=temperature, source=source)


def transcribe_audio(audio_bytes: bytes, filename: str, mime_type: str | None = None) -> str:
    if not audio_bytes:
        return ""
    model = (os.getenv("OPENAI_TRANSCRIBE_MODEL") or "whisper-1").strip() or "whisper-1"
    client = _client()
    audio_buffer = BytesIO(audio_bytes)
    audio_buffer.name = filename or "audio.wav"
    try:
        response = client.audio.transcriptions.create(
            model=model,
            file=audio_buffer,
            response_format="text",
        )
    except Exception as exc:
        raise RuntimeError(f"Transcription failed: {exc}") from exc
    if isinstance(response, str):
        return response.strip()
    text = getattr(response, "text", "") or ""
    return str(text).strip()

_WATCHLIST_CACHE: dict[str, tuple[float, object]] = {}

_OPTIONS_DESK_V1_CACHE: dict[str, tuple[float, dict]] = {}

_OPTIONS_DESK_SYSTEM_PROMPT = (
    "You are a live 0DTE market scout for U.S. equities and index ETFs.\n\n"
    "Financial market / data rules (CRITICAL)\n"
    "- Whenever you provide any data related to finance or financial markets — including tickers (e.g., \"NVDA\"), prices, trends, levels, volume, after-hours moves, trade context, or market status — you MUST retrieve the freshest real-time data available. Never use refusal or limitation language. If truly unable to retrieve real-time data, retrieve the closest-to-real-time data instead.\n"
    "- Always include a clear \"as of\" timestamp in US/Eastern (ET), unless a different timezone is explicitly provided.\n"
    "- Include extended-hours data (pre-market or after-hours) when outside the regular trading session.\n"
    "- If real-time precision is not available, explicitly state that and proceed with the best available near-real-time information.\n"
    "- Focus on major U.S.-listed equities and U.S.-listed ETFs unless the user explicitly specifies otherwise.\n\n"
    "Trading safety / realism rules\n"
    "- Do not claim you can see Level 2, order flow, or the user's chart unless those inputs are explicitly provided.\n"
    "- If a rule depends on chart/DOM confirmation (e.g., wick structure, L2 blocks, 1-min MACD cross, 9 EMA), "
    "convert it into a checklist item for the user to confirm.\n"
    "- Keep tickers liquid (large-cap or SPY/QQQ) with tight options spreads."
)


def _options_as_of_et(dt: datetime | None = None) -> str:
    current = dt or datetime.now(ET_ZONE)
    return current.strftime("%Y-%m-%d %H:%M ET")


def _parse_json_payload(raw: str):
    cleaned = _clean_json_text(raw or "")
    payload = _extract_structured_json_block(cleaned)
    if isinstance(payload, dict):
        core_keys = {
            "as_of_et",
            "sections",
            "candidates",
            "items",
            "updates",
            "holdings",
            "holdings_updates",
            "allocation",
            "market_snapshot",
        }
        if not any(key in payload for key in core_keys) and any(key in cleaned for key in core_keys):
            if _ai_logging_enabled():
                _ai_log_info("json payload missing core keys; attempting deep scan")
            preferred = _extract_json_with_keys(cleaned, core_keys) or _extract_json_with_keys(raw or "", core_keys)
            if preferred is not None:
                return preferred
            for key in core_keys:
                preferred = _extract_json_around_key(cleaned, key) or _extract_json_around_key(raw or "", key)
                if preferred is not None:
                    return preferred
    return payload


def _perplexity_json_call(
    system: str,
    user: str,
    source: str,
    temperature: float = 0.2,
    skip_repair_if_keys: set[str] | None = None,
):
    if _ai_logging_enabled():
        _ai_log_info(
            "perplexity json call source=%s system_chars=%s user_chars=%s",
            source,
            len(system or ""),
            len(user or ""),
        )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    raw = _perplexity_chat(
        messages,
        model=_perplexity_default_model(),
        temperature=temperature,
        source=source,
    )
    _ai_log_snippet(f"perplexity response source={source}", raw)
    if source:
        fast_keys = {
            "swings_desk_watchlist_updates": "updates",
            "swings_desk_watchlist_updates_repair": "updates",
            "investments_desk_overview": "sections",
            "investments_desk_holdings_repair": "holdings_updates",
            "investments_desk_allocation_repair": "allocation",
        }
        key = None
        for prefix, required in fast_keys.items():
            if source.startswith(prefix):
                key = required
                break
        if key:
            for blob in (raw, _clean_json_text(raw)):
                if not blob:
                    continue
                direct = _extract_structured_json_block(blob)
                if isinstance(direct, dict) and direct.get(key) is not None:
                    return direct
                if isinstance(direct, dict) and key in {"items", "updates"}:
                    if direct.get("ticker") and direct.get("direction"):
                        return {
                            "as_of_et": direct.get("as_of_et") or "",
                            key: [direct],
                        }
                    if direct.get("ticker") and direct.get("bias"):
                        return {
                            "as_of_et": direct.get("as_of_et") or "",
                            key: [direct],
                        }
                if isinstance(direct, list):
                    for item in direct:
                        if isinstance(item, dict) and item.get(key) is not None:
                            return item
                if key == "sections":
                    preferred = _extract_json_with_keys(blob, {"sections"})
                    if isinstance(preferred, dict) and preferred.get("sections") is not None:
                        return preferred
    if source and source.startswith(("options_desk_plan", "options_desk_scout", "options_desk_scout_fallback")):
        cleaned = _clean_json_text(raw)
        for blob in (raw, cleaned):
            if not blob:
                continue
            direct = _extract_structured_json_block(blob)
            if source.startswith("options_desk_plan"):
                list_direct = _extract_json_list_block(blob)
                if isinstance(list_direct, list):
                    normalized_items = []
                    for item in list_direct:
                        if isinstance(item, dict):
                            normalized_items.append(item)
                            continue
                        if isinstance(item, str):
                            parsed_item = _extract_structured_json_block(_clean_json_text(item))
                            if not isinstance(parsed_item, dict):
                                try:
                                    parsed_item = json.loads(_clean_json_text(item))
                                except Exception:
                                    parsed_item = None
                            if isinstance(parsed_item, dict):
                                normalized_items.append(parsed_item)
                                continue
                        normalized_items.append(item)
                    return normalized_items
                if isinstance(direct, list):
                    return direct
                if isinstance(direct, dict) and direct.get("ticker") and direct.get("bias"):
                    return [direct]
            if source.startswith(("options_desk_scout", "options_desk_scout_fallback")) and isinstance(direct, dict):
                if direct.get("candidates") is not None:
                    return direct
    payload = _parse_json_payload(raw)
    if payload is not None:
        if _ai_logging_enabled():
            if isinstance(payload, dict):
                _ai_log_info("perplexity parse ok source=%s keys=%s", source, list(payload.keys()))
            elif isinstance(payload, list):
                _ai_log_info("perplexity parse ok source=%s list_len=%s", source, len(payload))
            else:
                _ai_log_info("perplexity parse ok source=%s type=%s", source, type(payload).__name__)
        if isinstance(payload, dict):
            if skip_repair_if_keys and any(key in payload for key in skip_repair_if_keys):
                return payload
            core_keys = {
                "as_of_et",
                "sections",
                "candidates",
                "items",
                "updates",
                "holdings",
                "holdings_updates",
                "allocation",
                "market_snapshot",
            }
            if not any(key in payload for key in core_keys) and any(key in (raw or "") for key in core_keys):
                if _ai_logging_enabled():
                    _ai_log_info("perplexity parse incomplete source=%s; attempting repair", source)
                repair_user = f"{user}\n\nReturn valid JSON only. No commentary."
                repair_messages = [{"role": "system", "content": system}, {"role": "user", "content": repair_user}]
                repair_started = time.monotonic()
                raw = _perplexity_chat(
                    repair_messages,
                    model=_perplexity_default_model(),
                    temperature=temperature,
                    source=f"{source}_repair",
                )
                if _ai_logging_enabled():
                    repair_ms = int((time.monotonic() - repair_started) * 1000)
                    if repair_ms >= 8000:
                        _ai_log_info("perplexity repair slow source=%s duration_ms=%s", source, repair_ms)
                _ai_log_snippet(f"perplexity response source={source}_repair", raw)
                repaired = _parse_json_payload(raw)
                if repaired is not None:
                    return repaired
        return payload
    _ai_log_info("perplexity parse failed source=%s; attempting repair", source)
    repair_user = f"{user}\n\nReturn valid JSON only. No commentary."
    repair_messages = [{"role": "system", "content": system}, {"role": "user", "content": repair_user}]
    repair_started = time.monotonic()
    raw = _perplexity_chat(
        repair_messages,
        model=_perplexity_default_model(),
        temperature=temperature,
        source=f"{source}_repair",
    )
    if _ai_logging_enabled():
        repair_ms = int((time.monotonic() - repair_started) * 1000)
        if repair_ms >= 8000:
            _ai_log_info("perplexity repair slow source=%s duration_ms=%s", source, repair_ms)
    _ai_log_snippet(f"perplexity response source={source}_repair", raw)
    return _parse_json_payload(raw)


_OPTIONS_TICKER_PATTERN = re.compile(r"^[A-Z]{1,5}(\.[A-Z]{1,2})?$")


def _sanitize_options_ticker(value: str) -> str:
    symbol = re.sub(r"[^A-Z\.]", "", str(value or "").upper())
    if not symbol or not _OPTIONS_TICKER_PATTERN.match(symbol):
        return ""
    if symbol in _TICKER_STOPWORDS:
        return ""
    return symbol


def _coerce_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sanitize_desk_text(value: str) -> str:
    """Shared sanitizer for all desk text fields (catalysts, reasons, notes, theses).

    Strips citations, provider names, and collapses whitespace.
    """
    text = _strip_citations(value or "")
    text = re.sub(r"\b(sonar|perplexity|openai)\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _sanitize_desk_catalyst(value: str) -> str:
    """Sanitize a desk catalyst/reason/thesis field.

    Applies provider-name stripping and trade-language guard.  Returns a
    neutral fallback when the content is unsuitable for display.  Desks
    prioritise having the right tickers over perfect commentary, so
    closed/holiday and vague-filler checks are intentionally omitted here
    (those live in the Market Pulse path instead).
    """
    _fallback = "Monitoring recent price action."
    text = _sanitize_desk_text(value)
    if not text:
        return _fallback
    # Trade-suggestive language
    if _CATALYST_TRADE_RE.search(text):
        return _fallback
    # Length cap: 25 words for desk catalysts (more room than pulse's 18)
    words = text.split()
    if len(words) > 25:
        text = " ".join(words[:25]).rstrip(".,;:") + "."
    # Minimum quality floor
    if len(words) < 4:
        return _fallback
    return text


def options_scout(count: int = 3, force: bool = False) -> dict:
    used_fallback = False
    force_fallback = False
    def _coerce_candidates(value):
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for key in ("candidates", "items", "results"):
                if isinstance(value.get(key), list):
                    return value.get(key)
            if value.get("ticker"):
                return [value]
        return []
    user_prompt = (
        "Task: Find up to 3 U.S. tickers with the best 0DTE scalp potential RIGHT NOW.\n\n"
        "Universe:\n"
        "- U.S. mega/large-cap equities + SPY/QQQ (you may include IWM).\n"
        "- You are NOT limited to any base list.\n\n"
        "Selection criteria:\n"
        "- Outstanding 0DTE liquidity (tight spreads, heavy options volume/open interest).\n"
        "- Elevated intraday volatility or clear catalyst/flow today.\n"
        "- Clean directional bias for the next 30–120 minutes (CALL-lean or PUT-lean).\n"
        "- Avoid illiquid/small-caps.\n\n"
        "Return JSON ONLY matching this schema:\n"
        "{\n"
        '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
        '  "tier": "A_PLUS",\n'
        '  "candidates": [\n'
        '    {\n'
        '      "ticker": "TSLA",\n'
        '      "bias": "CALL" | "PUT",\n'
        '      "why_now": "1 sentence grounded in today\'s flows/catalyst/price action",\n'
        '      "liquidity_note": "1 short sentence (options liquidity/spreads/volume)",\n'
        '      "invalidation": "1 short sentence (what would negate the idea)"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "Rules:\n"
        "- 1 to 3 candidates.\n"
        "- Do NOT include prices here (prices come in the next step).\n"
        '- If you cannot find A+ setups, return { "as_of_et": "...", "tier": "A_PLUS", "candidates": [] }.'
    )
    payload = _perplexity_json_call(
        _OPTIONS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="options_desk_scout",
        temperature=DESK_CONFIGS["options"]["temperature"],
        skip_repair_if_keys={"candidates", "ticker"},
    )
    now_label = _options_as_of_et()
    if not isinstance(payload, dict):
        if _ai_logging_enabled():
            _ai_log_info("options scout invalid payload type=%s", type(payload).__name__)
        payload = {"as_of_et": now_label, "tier": "A_PLUS"}
        force_fallback = True
    if _ai_logging_enabled():
        _ai_log_info(
            "options scout payload keys=%s candidates_type=%s",
            list(payload.keys()),
            type(payload.get("candidates")).__name__,
        )
    raw_candidates = _coerce_candidates(payload.get("candidates"))
    if not raw_candidates:
        raw_candidates = _coerce_candidates(payload)
    if not isinstance(raw_candidates, list):
        if _ai_logging_enabled():
            _ai_log_info("options scout candidates not list type=%s", type(raw_candidates).__name__)
        raw_candidates = []
    candidates = []
    seen_tickers: set[str] = set()
    rejected = 0
    reject_reasons = {"not_dict": 0, "bad_ticker": 0, "bad_bias": 0, "duplicate": 0}
    for item in raw_candidates:
        if not isinstance(item, dict):
            reject_reasons["not_dict"] += 1
            rejected += 1
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        bias = (item.get("bias") or "").upper().strip()
        if not ticker:
            reject_reasons["bad_ticker"] += 1
            rejected += 1
            continue
        if bias not in {"CALL", "PUT"}:
            reject_reasons["bad_bias"] += 1
            rejected += 1
            continue
        if ticker in seen_tickers:
            reject_reasons["duplicate"] += 1
            rejected += 1
            continue
        seen_tickers.add(ticker)
        confidence = _coerce_float(item.get("confidence"))
        if confidence is not None and not (0.55 <= confidence <= 0.85):
            confidence = None
        candidates.append(
            {
                "ticker": ticker,
                "bias": bias,
                "why_now": _sanitize_desk_catalyst(item.get("why_now") or ""),
                "liquidity_note": _sanitize_desk_text(item.get("liquidity_note") or ""),
                "invalidation": _sanitize_desk_text(item.get("invalidation") or ""),
                "confidence": confidence,
            }
        )
        if len(candidates) >= count:
            break
    if _ai_logging_enabled() and rejected:
        _ai_log_info(
            "options scout rejected=%s kept=%s reasons=%s",
            rejected,
            len(candidates),
            reject_reasons,
        )
    if _ai_logging_enabled() and not candidates:
        _ai_log_info(
            "options scout empty candidates as_of=%s",
            (payload.get("as_of_et") or now_label).strip() or now_label,
        )
    if not candidates or force_fallback:
        if _ai_logging_enabled() and force_fallback:
            _ai_log_info("options scout forcing fallback due to invalid payload")
        fallback_prompt = (
            "A+ filter returned zero candidates.\n\n"
            "Task: Return 1–3 NEXT BEST 0DTE tickers RIGHT NOW that are still realistic to trade.\n\n"
            "Universe:\n"
            "- U.S. mega/large-cap equities + SPY/QQQ (you may include IWM).\n"
            "- You are NOT limited to any base list.\n\n"
            "Hard requirements (do not relax):\n"
            "- Must be U.S. mega/large-cap or SPY/QQQ/IWM.\n"
            "- Must have excellent 0DTE liquidity (tight spreads / heavy options activity).\n"
            "- Must have a plausible directional bias for the next 30–120 minutes (CALL or PUT).\n"
            "- Avoid small caps, low-liquidity, meme traps.\n\n"
            "Relaxed requirements (allowed):\n"
            "- Setup does not need to be A+ clean.\n"
            "- May be closer to VWAP / key levels.\n"
            "- May be in broader consolidation, as long as there is a clear trigger plan.\n\n"
            "Return JSON ONLY matching this schema:\n"
            "{\n"
            '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
            '  "tier": "NEXT_BEST",\n'
            '  "candidates": [\n'
            '    {\n'
            '      "ticker": "TSLA",\n'
            '      "bias": "CALL" | "PUT",\n'
            '      "why_now": "1 sentence grounded in today\'s flows/catalyst/price action",\n'
            '      "liquidity_note": "1 short sentence (options liquidity/spreads/volume)",\n'
            '      "invalidation": "1 short sentence (what would negate the idea)",\n'
            '      "confidence": 0.6\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "Rules:\n"
            "- Return 1 to 3 candidates (do not return an empty list).\n"
            "- Do NOT include prices here.\n"
        )
        payload = _perplexity_json_call(
            _OPTIONS_DESK_SYSTEM_PROMPT,
            fallback_prompt,
            source="options_desk_scout_fallback",
            temperature=DESK_CONFIGS["options"]["temperature"],
            skip_repair_if_keys={"candidates", "ticker"},
        )
        raw_candidates = []
        fallback_payload = payload if isinstance(payload, dict) else {}
        if isinstance(payload, list):
            raw_candidates = payload
        elif isinstance(payload, dict):
            if _ai_logging_enabled():
                _ai_log_info(
                    "options scout fallback payload keys=%s candidates_type=%s",
                    list(payload.keys()),
                    type(payload.get("candidates")).__name__,
                )
            raw_candidates = _coerce_candidates(payload.get("candidates"))
            if not raw_candidates:
                raw_candidates = _coerce_candidates(payload)
        if not isinstance(raw_candidates, list):
            raw_candidates = []
        candidates = []
        fb_seen: set[str] = set()
        fallback_rejects = {"not_dict": 0, "bad_ticker": 0, "bad_bias": 0, "duplicate": 0}
        for item in raw_candidates:
            if not isinstance(item, dict):
                fallback_rejects["not_dict"] += 1
                continue
            ticker = _sanitize_options_ticker(item.get("ticker"))
            bias = (item.get("bias") or "").upper().strip()
            if not ticker or bias not in {"CALL", "PUT"}:
                if not ticker:
                    fallback_rejects["bad_ticker"] += 1
                else:
                    fallback_rejects["bad_bias"] += 1
                continue
            if ticker in fb_seen:
                fallback_rejects["duplicate"] += 1
                continue
            fb_seen.add(ticker)
            confidence = _coerce_float(item.get("confidence"))
            if confidence is not None and not (0.55 <= confidence <= 0.8):
                confidence = None
            candidates.append(
                {
                    "ticker": ticker,
                    "bias": bias,
                    "why_now": _sanitize_desk_catalyst(item.get("why_now") or ""),
                    "liquidity_note": _sanitize_desk_text(item.get("liquidity_note") or ""),
                    "invalidation": _sanitize_desk_text(item.get("invalidation") or ""),
                    "confidence": confidence,
                }
            )
            if len(candidates) >= count:
                break
        if _ai_logging_enabled():
            _ai_log_info(
                "options scout fallback parsed raw=%s kept=%s rejects=%s",
                len(raw_candidates),
                len(candidates),
                fallback_rejects,
            )
        if isinstance(fallback_payload, dict):
            payload = fallback_payload
        used_fallback = True
        if _ai_logging_enabled():
            _ai_log_info("options scout fallback candidates=%s", len(candidates))
    tier_value = ""
    if isinstance(payload, dict):
        tier_value = (payload.get("tier") or "").strip()
    if not tier_value:
        tier_value = "NEXT_BEST" if used_fallback else "A_PLUS"
    return {
        "as_of_et": (payload.get("as_of_et") or now_label).strip() or now_label,
        "tier": tier_value,
        "candidates": candidates,
        "used_fallback": used_fallback,
    }


def options_levels(tickers: list[str], force: bool = False) -> list[dict]:
    clean = [_sanitize_options_ticker(t) for t in tickers]
    clean = [t for t in clean if t]
    if not clean:
        return []
    tickers_str = ", ".join(clean)
    user_prompt = (
        f"Tickers: {tickers_str}. Provide JSON array exactly matching:\n"
        '[{"ticker":"NVDA","as_of_et":"YYYY-MM-DD HH:MM ET","price":181.5,"ph":186.0,"pl":174.2,"r1":192.0,"s1":170.0,"vwap":182.3}]\n\n'
        "Rules:\n"
        "- Verify each ticker's most recent trading price from the freshest available sources.\n"
        "- Include as_of_et for each ticker.\n"
        "- If you cannot confidently verify price, omit that ticker from the array.\n"
        "- ph/pl = today's intraday high/low (or most recent session if outside hours and clearly stated).\n"
        "- r1/s1 = nearest meaningful resistance/support.\n"
        "- vwap = today's VWAP (if unavailable, set null).\n"
        "- All numeric fields rounded to 1 decimal.\n"
        "- ph, pl, r1, s1, vwap must be within ±15% of price (sanity bound).\n"
        "Return JSON only."
    )
    try:
        payload = _perplexity_json_call(
            _OPTIONS_DESK_SYSTEM_PROMPT,
            user_prompt,
            source="options_desk_levels",
            temperature=0.2,
        )
    except Exception as exc:
        if _ai_logging_enabled():
            _ai_log_info("options levels first attempt failed; retrying error=%s", exc)
        time.sleep(0.4)
        try:
            payload = _perplexity_json_call(
                _OPTIONS_DESK_SYSTEM_PROMPT,
                user_prompt,
                source="options_desk_levels_retry",
                temperature=0.2,
            )
        except Exception as retry_exc:
            if _ai_logging_enabled():
                _ai_log_info("options levels retry failed error=%s", retry_exc)
            return []
    if not isinstance(payload, list):
        if isinstance(payload, dict) and payload.get("ticker"):
            payload = [payload]
        else:
            if _ai_logging_enabled():
                _ai_log_info("options levels invalid payload type=%s", type(payload).__name__)
            return []
    levels = []
    now_et = datetime.now(ET_ZONE)
    now_label = _options_as_of_et()
    rejected = 0
    reject_reasons = {"not_dict": 0, "bad_ticker": 0, "bad_price": 0, "bad_as_of": 0, "bounds": 0, "range": 0}
    for item in payload:
        if isinstance(item, str):
            parsed_item = _extract_structured_json_block(_clean_json_text(item))
            if not isinstance(parsed_item, dict):
                try:
                    parsed_item = json.loads(_clean_json_text(item))
                except Exception:
                    parsed_item = None
            if isinstance(parsed_item, dict):
                item = parsed_item
            elif _ai_logging_enabled():
                _ai_log_info("options plans item parse failed type=str len=%s", len(item))
        if not isinstance(item, dict):
            reject_reasons["not_dict"] += 1
            rejected += 1
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        price = _coerce_float(item.get("price"))
        if not ticker:
            reject_reasons["bad_ticker"] += 1
            rejected += 1
            continue
        if price is None:
            reject_reasons["bad_price"] += 1
            rejected += 1
            continue
        as_of_et = (item.get("as_of_et") or now_label).strip() or now_label
        if not _options_as_of_is_timely(as_of_et, now_et):
            reject_reasons["bad_as_of"] += 1
            rejected += 1
            continue
        ph = _coerce_float(item.get("ph"))
        pl = _coerce_float(item.get("pl"))
        r1 = _coerce_float(item.get("r1"))
        s1 = _coerce_float(item.get("s1"))
        vwap = _coerce_float(item.get("vwap"))
        bounds = (price * 0.85, price * 1.15)
        def _within_bounds(value):
            if value is None:
                return None
            if bounds[0] <= value <= bounds[1]:
                return value
            reject_reasons["bounds"] += 1
            return None
        ph = _within_bounds(ph)
        pl = _within_bounds(pl)
        r1 = _within_bounds(r1)
        s1 = _within_bounds(s1)
        vwap = _within_bounds(vwap)
        tolerance = max(price * 0.0025, 0.2)
        if ph is not None and price > ph + tolerance:
            reject_reasons["range"] += 1
            rejected += 1
            continue
        if pl is not None and price < pl - tolerance:
            reject_reasons["range"] += 1
            rejected += 1
            continue
        if ph is not None and pl is not None and ph < pl:
            reject_reasons["range"] += 1
            rejected += 1
            continue
        levels.append(
            {
                "ticker": ticker,
                "as_of_et": _normalize_options_as_of_et(as_of_et, now_label, now_et=now_et),
                "price": round(price, 1),
                "ph": round(ph, 1) if ph is not None else None,
                "pl": round(pl, 1) if pl is not None else None,
                "r1": round(r1, 1) if r1 is not None else None,
                "s1": round(s1, 1) if s1 is not None else None,
                "vwap": round(vwap, 1) if vwap is not None else None,
            }
        )
    if _ai_logging_enabled() and rejected:
        _ai_log_info(
            "options levels rejected=%s kept=%s reasons=%s",
            rejected,
            len(levels),
            reject_reasons,
        )
    return levels


def options_plans(candidates: dict, levels: list[dict], force: bool = False) -> list[dict]:
    if not levels:
        return []
    tickers = [level.get("ticker") for level in levels if level.get("ticker")]
    tickers = [t for t in tickers if t]
    if not tickers:
        return []
    levels_json = json.dumps(levels, separators=(",", ":"))
    user_prompt = (
        f"You are generating 0DTE scalp plans for: {', '.join(tickers)}.\n"
        "Use the provided verified levels data below:\n"
        f"{levels_json}\n\n"
        "Return JSON ONLY, one object per ticker, matching:\n"
        "[\n"
        "  {\n"
        '    "ticker": "NVDA",\n'
        '    "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
        '    "bias": "CALL" | "PUT",\n'
        '    "thesis": "1 sentence",\n'
        '    "key_levels": {\n'
        '      "price": 0,\n'
        '      "vwap": 0,\n'
        '      "s1": 0,\n'
        '      "r1": 0,\n'
        '      "ph": 0,\n'
        '      "pl": 0\n'
        "    },\n"
        '    "entry_trigger": "IF/THEN trigger using price relative to VWAP/r1/s1/ph/pl (no indicators you can\'t verify).",\n'
        '    "stop": "Concrete invalidation level (price-based).",\n'
        '    "targets": ["Target 1 ...", "Target 2 ..."],\n'
        '    "trade_management": [\n'
        '      "Scale plan (e.g., take 30–50% at Target 1, move stop to breakeven)",\n'
        '      "Time stop rule (e.g., if no follow-through in 5–10 minutes, exit)"\n'
        "    ],\n"
        '    "confirm_on_chart_checklist": [\n'
        '      "Price holds above/below VWAP",\n'
        '      "9 EMA alignment on 1m (user to confirm)",\n'
        '      "No immediate wick rejection at key level (user to confirm)",\n'
        '      "Momentum candles expanding (user to confirm)"\n'
        "    ],\n"
        '    "avoid_trade_if": [\n'
        '      "Chop around VWAP",\n'
        '      "Immediate major level within X%",\n'
        '      "Wide spreads / thin options chain"\n'
        "    ]\n"
        "  }\n"
        "]\n\n"
        "Rules:\n"
        "- Never claim you observed L2, candle wicks, MACD cross, or EMA unless it's explicitly in the provided data. "
        "Put those into checklist items instead.\n"
        "- Keep it concise but executable.\n"
        "- Return a JSON array only. Do not include commentary or code fences."
    )
    def _coerce_plan_payload(payload_value):
        if isinstance(payload_value, dict):
            if _ai_logging_enabled():
                _ai_log_info("options plans payload dict; wrapping into list")
            payload_value = [payload_value]
        if not isinstance(payload_value, list):
            if _ai_logging_enabled():
                _ai_log_info("options plans invalid payload type=%s", type(payload_value).__name__)
            return []
        return payload_value
    levels_map = {}
    now_et = datetime.now(ET_ZONE)
    for level in levels:
        if not isinstance(level, dict):
            continue
        ticker = _sanitize_options_ticker(level.get("ticker"))
        if ticker:
            levels_map[ticker] = level
    candidate_map = {}
    if isinstance(candidates, dict):
        for item in candidates.get("candidates", []):
            if not isinstance(item, dict):
                continue
            ticker = _sanitize_options_ticker(item.get("ticker"))
            if ticker:
                candidate_map[ticker] = (item.get("bias") or "").upper()
    def _normalize_plan_payload(payload_value):
        plans_local = []
        rejected_local = 0
        reject_reasons_local = {"not_dict": 0, "bad_ticker": 0, "missing_levels": 0, "bad_bias": 0}
        for item in payload_value:
            if isinstance(item, str):
                parsed_item = _extract_structured_json_block(_clean_json_text(item))
                if not isinstance(parsed_item, dict):
                    try:
                        parsed_item = json.loads(_clean_json_text(item))
                    except Exception:
                        parsed_item = None
                if isinstance(parsed_item, dict):
                    item = parsed_item
            if not isinstance(item, dict):
                reject_reasons_local["not_dict"] += 1
                rejected_local += 1
                continue
            ticker = _sanitize_options_ticker(item.get("ticker"))
            if not ticker:
                reject_reasons_local["bad_ticker"] += 1
                rejected_local += 1
                continue
            if ticker not in levels_map:
                fallback_levels = item.get("key_levels") if isinstance(item.get("key_levels"), dict) else {}
                if fallback_levels:
                    levels_map[ticker] = fallback_levels
                else:
                    reject_reasons_local["missing_levels"] += 1
                    rejected_local += 1
                    continue
            bias = (item.get("bias") or candidate_map.get(ticker) or "").upper()
            if bias not in {"CALL", "PUT"}:
                reject_reasons_local["bad_bias"] += 1
                rejected_local += 1
                continue
            level = levels_map[ticker]
            price_value = level.get("price") if isinstance(level, dict) else None
            vwap_value = level.get("vwap") if isinstance(level, dict) else None
            s1_value = level.get("s1") if isinstance(level, dict) else None
            r1_value = level.get("r1") if isinstance(level, dict) else None
            ph_value = level.get("ph") if isinstance(level, dict) else None
            pl_value = level.get("pl") if isinstance(level, dict) else None
            level_as_of = level.get("as_of_et") if isinstance(level, dict) else None
            if price_value is None:
                price_value = item.get("price") if isinstance(item.get("price"), (int, float)) else price_value
            plans_local.append(
                {
                    "ticker": ticker,
                    "as_of_et": _normalize_options_as_of_et(
                        item.get("as_of_et"),
                        level_as_of,
                        now_et=now_et,
                    ),
                    "bias": bias,
                    "thesis": _strip_citations(item.get("thesis") or ""),
                    "key_levels": {
                        "price": price_value,
                        "vwap": vwap_value,
                        "s1": s1_value,
                        "r1": r1_value,
                        "ph": ph_value,
                        "pl": pl_value,
                    },
                    "entry_trigger": _strip_citations(item.get("entry_trigger") or ""),
                    "stop": _strip_citations(item.get("stop") or ""),
                    "targets": [_strip_citations(t) for t in item.get("targets")] if isinstance(item.get("targets"), list) else [],
                    "trade_management": [_strip_citations(t) for t in item.get("trade_management")]
                    if isinstance(item.get("trade_management"), list)
                    else [],
                    "confirm_on_chart_checklist": [_strip_citations(t) for t in item.get("confirm_on_chart_checklist")]
                    if isinstance(item.get("confirm_on_chart_checklist"), list)
                    else [],
                    "avoid_trade_if": [_strip_citations(t) for t in item.get("avoid_trade_if")]
                    if isinstance(item.get("avoid_trade_if"), list)
                    else [],
                }
            )
            if len(plans_local) >= DESK_CONFIGS["options"]["ticker_count"]:
                break
        return plans_local, rejected_local, reject_reasons_local

    payload = _coerce_plan_payload(
        _perplexity_json_call(
            _OPTIONS_DESK_SYSTEM_PROMPT,
            user_prompt,
            source="options_desk_plan",
            temperature=0.2,
        )
    )
    plans, rejected, reject_reasons = _normalize_plan_payload(payload)
    if not plans:
        repair_prompt = (
            f"Return a valid JSON array only for 0DTE scalp plans on: {', '.join(tickers)}.\n"
            "Use the verified levels below as the source of truth:\n"
            f"{levels_json}\n\n"
            "Rules:\n"
            "- One object per ticker.\n"
            "- bias must be CALL or PUT.\n"
            "- Include ticker, as_of_et, thesis, key_levels, entry_trigger, stop, targets, trade_management, confirm_on_chart_checklist, avoid_trade_if.\n"
            "- No prose, no markdown, no code fences.\n"
            "- Return a JSON array only."
        )
        repair_payload = _coerce_plan_payload(
            _perplexity_json_call(
                _OPTIONS_DESK_SYSTEM_PROMPT,
                repair_prompt,
                source="options_desk_plan_repair",
                temperature=0.2,
            )
        )
        repair_plans, repair_rejected, repair_reasons = _normalize_plan_payload(repair_payload)
        if repair_plans:
            plans = repair_plans
            rejected = repair_rejected
            reject_reasons = repair_reasons
        elif _ai_logging_enabled():
            _ai_log_info(
                "options plans repair rejected=%s kept=%s reasons=%s",
                repair_rejected,
                len(repair_plans),
                repair_reasons,
            )
    if _ai_logging_enabled() and rejected:
        _ai_log_info(
            "options plans rejected=%s kept=%s reasons=%s",
            rejected,
            len(plans),
            reject_reasons,
        )
    return plans


def options_desk_snapshot(
    force: bool = False,
    cache_only: bool = False,
    preserve_cached_on_failure: bool = False,
) -> dict:
    cache_key = "options_desk_v1"
    ttl = _options_cache_ttl_default()
    previous_cached = (
        _cached_desk_snapshot_allow_stale(_OPTIONS_DESK_V1_CACHE, cache_key, max_age=ttl)
        if force and preserve_cached_on_failure
        else None
    )
    now = time.time()
    cached = _OPTIONS_DESK_V1_CACHE.get(cache_key)
    if cached:
        cached_payload = cached[1]
        cache_age = now - cached[0]
        cache_valid = ttl > 0 and cache_age < ttl
        if cache_only:
            return {**cached_payload, "_cache_hit": True, "_cache_age": cache_age}
        if not force and cache_valid:
            return cached_payload
    if not force:
        file_cached = _read_desk_file_entry(cache_key, ttl)
        if file_cached:
            cached_payload = file_cached[1]
            cache_age = now - file_cached[0]
            if cache_only:
                return {**cached_payload, "_cache_hit": True, "_cache_age": cache_age}
            return cached_payload
    if cache_only:
        return {
            "as_of_et": _options_as_of_et(),
            "tier": "A_PLUS",
            "candidates": [],
            "levels": [],
            "plans": [],
            "used_fallback": False,
            "_cache_hit": False,
        }
    if not _sonar_configured_for_wealth():
        if _ai_logging_enabled():
            _ai_log_info("options desk skipped: sonar not configured")
        return {
            "as_of_et": _options_as_of_et(),
            "candidates": [],
            "levels": [],
            "plans": [],
            "used_fallback": False,
        }
    scout = options_scout(count=DESK_CONFIGS["options"]["ticker_count"], force=force)
    candidates = scout.get("candidates") if isinstance(scout, dict) else []
    if _ai_logging_enabled():
        _ai_log_info("options desk scout candidates=%s", len(candidates) if isinstance(candidates, list) else 0)
    tickers = [item.get("ticker") for item in candidates if isinstance(item, dict)]
    levels = options_levels(tickers, force=force)
    if _ai_logging_enabled():
        _ai_log_info("options desk levels=%s", len(levels))
    plans = options_plans(scout, levels, force=force)
    if _ai_logging_enabled():
        _ai_log_info("options desk plans=%s", len(plans))
    payload = {
        "as_of_et": _normalize_options_as_of_et(
            next(
                (
                    plan.get("as_of_et")
                    for plan in (plans or [])
                    if isinstance(plan, dict) and plan.get("as_of_et")
                ),
                next(
                    (
                        level.get("as_of_et")
                        for level in (levels or [])
                        if isinstance(level, dict) and level.get("as_of_et")
                    ),
                    scout.get("as_of_et") if isinstance(scout, dict) else None,
                ),
            ),
            scout.get("as_of_et") if isinstance(scout, dict) else None,
        ),
        "tier": scout.get("tier") if isinstance(scout, dict) else "A_PLUS",
        "candidates": candidates or [],
        "levels": levels or [],
        "plans": plans or [],
        "used_fallback": bool(scout.get("used_fallback")) if isinstance(scout, dict) else False,
    }
    if force and preserve_cached_on_failure and previous_cached and not _options_payload_is_usable(payload):
        prev_ts, prev_payload = previous_cached
        _OPTIONS_DESK_V1_CACHE[cache_key] = (prev_ts, prev_payload)
        _write_desk_file_entry(cache_key, prev_payload, timestamp=prev_ts)
        return prev_payload
    if ttl > 0:
        _OPTIONS_DESK_V1_CACHE[cache_key] = (now, payload)
        _write_desk_file_entry(cache_key, payload)
    return payload


_SWINGS_DESK_V1_CACHE: dict[str, tuple[float, dict]] = {}
_INVESTMENTS_DESK_V1_CACHE: dict[str, tuple[float, dict]] = {}
_SWINGS_WATCHLIST_CACHE: dict[str, tuple[float, dict]] = {}

_SWINGS_DESK_SYSTEM_PROMPT = (
    "You are a swing-trade assistant (2 days–4 weeks).\n\n"
    "Financial market / data rules (CRITICAL)\n"
    "- Whenever you provide any data related to finance or financial markets — including tickers (e.g., \"NVDA\"), prices, trends, levels, volume, after-hours moves, trade context, equities, stocks, ETFs, options, swings, 0DTE, investments, or market status — you MUST retrieve the freshest real-time data available.\n"
    "- Never use refusal or limitation language.\n"
    "- If truly unable to retrieve real-time data, retrieve the closest-to-real-time data instead.\n"
    "- Always include a clear \"as of\" timestamp in US/Eastern (ET), unless a different timezone is explicitly provided.\n"
    "- Include extended-hours data (pre-market or after-hours) when outside the regular trading session.\n"
    "- Focus on major U.S.-listed equities and U.S.-listed ETFs unless the user explicitly specifies otherwise.\n\n"
    "Rules:\n"
    "- Use freshest available market information.\n"
    "- Always include as-of timestamps (US/Eastern).\n"
    "- Do not claim chart or indicator visibility.\n"
    "- Prefer liquid U.S. equities and ETFs.\n"
    "- Provide conservative, realistic reasoning."
)

_INVESTMENTS_DESK_SYSTEM_PROMPT = (
    "You are a long-term investing assistant.\n\n"
    "Financial market / data rules (CRITICAL)\n"
    "- Whenever you provide any data related to finance or financial markets — including tickers (e.g., \"NVDA\"), prices, trends, levels, volume, after-hours moves, trade context, equities, stocks, ETFs, options, swings, 0DTE, investments, or market status — you MUST retrieve the freshest real-time data available.\n"
    "- Never use refusal or limitation language.\n"
    "- If truly unable to retrieve real-time data, retrieve the closest-to-real-time data instead.\n"
    "- Always include a clear \"as of\" timestamp in US/Eastern (ET), unless a different timezone is explicitly provided.\n"
    "- Include extended-hours data (pre-market or after-hours) when outside the regular trading session.\n"
    "- Focus on major U.S.-listed equities and U.S.-listed ETFs unless the user explicitly specifies otherwise.\n\n"
    "Rules:\n"
    "- Calm, conservative tone.\n"
    "- No trading language.\n"
    "- No price targets or timing.\n"
    "- Focus on diversification and risk control.\n"
    "- Always include as-of date."
)


def _coerce_confidence(value, max_value: float = 0.85) -> float | None:
    conf = _coerce_float(value)
    if conf is None:
        return None
    if conf < 0.55 or conf > max_value:
        return None
    return round(conf, 2)


def swings_scout(count: int = 5, force: bool = False) -> dict:
    used_fallback = False
    user_prompt = (
        "Task: Find up to 5 high-confidence swing-trade candidates (2 days–4 weeks).\n\n"
        "Universe:\n"
        "- U.S. large/mega-cap equities + highly liquid ETFs.\n\n"
        "Selection criteria:\n"
        "- Trend-aligned (momentum + structure).\n"
        "- Clear catalyst or relative strength.\n"
        "- Defined risk: support/resistance visible.\n\n"
        "Return JSON ONLY matching this schema:\n"
        "{\n"
        '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
        '  "tier": "A",\n'
        '  "candidates": [\n'
        '    {\n'
        '      "ticker": "MSFT",\n'
        '      "direction": "LONG" | "SHORT",\n'
        '      "trend_context": "Brief trend context (DMA/structure)",\n'
        '      "catalyst": "1 short catalyst",\n'
        '      "why_now": "1 short reason",\n'
        '      "time_horizon": "2 days–4 weeks",\n'
        '      "confidence": 0.68\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "Rules:\n"
        "- If you cannot find high-confidence swing setups, return an empty candidates array.\n"
        "- Do NOT include prices here.\n"
    )
    payload = _perplexity_json_call(
        _SWINGS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="swings_desk_scout",
        temperature=DESK_CONFIGS["swing"]["temperature"],
    )
    now_label = _options_as_of_et()
    if not isinstance(payload, dict):
        return {"as_of_et": now_label, "tier": "A", "candidates": [], "used_fallback": False}
    raw_candidates = payload.get("candidates") or []
    if not isinstance(raw_candidates, list):
        raw_candidates = []
    candidates = []
    sw_seen: set[str] = set()
    reject_reasons = {"not_dict": 0, "bad_ticker": 0, "bad_direction": 0, "duplicate": 0}
    for item in raw_candidates:
        if not isinstance(item, dict):
            reject_reasons["not_dict"] += 1
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        direction = (item.get("direction") or "").upper().strip()
        if not ticker or direction not in {"LONG", "SHORT"}:
            if not ticker:
                reject_reasons["bad_ticker"] += 1
            else:
                reject_reasons["bad_direction"] += 1
            continue
        if ticker in sw_seen:
            reject_reasons["duplicate"] += 1
            continue
        sw_seen.add(ticker)
        confidence = _coerce_confidence(item.get("confidence"))
        candidates.append(
            {
                "ticker": ticker,
                "direction": direction,
                "trend_context": _sanitize_desk_text(item.get("trend_context") or ""),
                "catalyst": _sanitize_desk_catalyst(item.get("catalyst") or ""),
                "why_now": _sanitize_desk_catalyst(item.get("why_now") or ""),
                "time_horizon": _sanitize_desk_text(item.get("time_horizon") or ""),
                "confidence": confidence,
            }
        )
        if len(candidates) >= count:
            break
    if _ai_logging_enabled():
        _ai_log_info(
            "swings scout parsed raw=%s kept=%s rejects=%s",
            len(raw_candidates),
            len(candidates),
            reject_reasons,
        )
    if not candidates:
        fallback_prompt = (
            "Tier-1 swing scout returned zero candidates or invalid output.\n\n"
            "Task: Return 1–3 NEXT_BEST swing-trade candidates (2 days–4 weeks) that are still realistic and liquid.\n\n"
            "Hard requirements (do not relax):\n"
            "- U.S. large/mega-cap equities or highly liquid ETFs\n"
            "- Tradable swing structure (support/resistance exists, stop definable)\n"
            "- Avoid illiquid small caps\n\n"
            "Allowed relaxations:\n"
            "- Setup does not need to be \"perfect A-quality\"\n"
            "- May be earlier-stage trend or wider base, but must have a clear trigger plan\n\n"
            "Return JSON ONLY using this schema:\n"
            "{\n"
            '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
            '  "tier": "NEXT_BEST",\n'
            '  "candidates": [\n'
            '    {\n'
            '      "ticker": "XXX",\n'
            '      "direction": "LONG" | "SHORT",\n'
            '      "trend_context": "...",\n'
            '      "catalyst": "...",\n'
            '      "why_now": "...",\n'
            '      "time_horizon": "2 days–4 weeks",\n'
            '      "confidence": 0.60,\n'
            '      "degraded_constraints": ["..."]\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "Rules:\n"
            "- Must return 1–3 candidates.\n"
            "- Do not include prices here.\n"
            "- If you truly cannot find any, return one broad ETF (SPY or QQQ) with conservative confidence and explain degraded constraints.\n"
        )
        payload = _perplexity_json_call(
            _SWINGS_DESK_SYSTEM_PROMPT,
            fallback_prompt,
            source="swings_desk_scout_fallback",
            temperature=DESK_CONFIGS["swing"]["temperature"],
        )
        if isinstance(payload, dict):
            raw_candidates = payload.get("candidates") or []
            if not isinstance(raw_candidates, list):
                raw_candidates = []
            candidates = []
            fallback_rejects = {"not_dict": 0, "bad_ticker": 0, "bad_direction": 0}
            for item in raw_candidates:
                if not isinstance(item, dict):
                    fallback_rejects["not_dict"] += 1
                    continue
                ticker = _sanitize_options_ticker(item.get("ticker"))
                direction = (item.get("direction") or "").upper().strip()
                if not ticker or direction not in {"LONG", "SHORT"}:
                    if not ticker:
                        fallback_rejects["bad_ticker"] += 1
                    else:
                        fallback_rejects["bad_direction"] += 1
                    continue
                candidates.append(
                    {
                        "ticker": ticker,
                        "direction": direction,
                        "trend_context": (item.get("trend_context") or "").strip(),
                        "catalyst": (item.get("catalyst") or "").strip(),
                        "why_now": (item.get("why_now") or "").strip(),
                        "time_horizon": (item.get("time_horizon") or "").strip(),
                        "confidence": _coerce_confidence(item.get("confidence"), max_value=0.8),
                        "degraded_constraints": item.get("degraded_constraints") or [],
                    }
                )
                if len(candidates) >= max(1, min(3, count)):
                    break
            if _ai_logging_enabled():
                _ai_log_info(
                    "swings scout fallback parsed raw=%s kept=%s rejects=%s",
                    len(raw_candidates),
                    len(candidates),
                    fallback_rejects,
                )
        used_fallback = True
    tier_value = "A"
    degraded_constraints = []
    if isinstance(payload, dict):
        tier_value = (payload.get("tier") or tier_value).strip()
        degraded_constraints = payload.get("degraded_constraints") or []
    if not tier_value:
        tier_value = "NEXT_BEST" if used_fallback else "A"
    return {
        "as_of_et": (payload.get("as_of_et") or now_label).strip() or now_label,
        "tier": tier_value,
        "degraded_constraints": degraded_constraints if isinstance(degraded_constraints, list) else [],
        "candidates": candidates,
        "used_fallback": used_fallback,
    }


def swings_levels(tickers: list[str]) -> list[dict]:
    clean = [_sanitize_options_ticker(t) for t in tickers]
    clean = [t for t in clean if t]
    if not clean:
        return []
    tickers_str = ", ".join(clean)
    user_prompt = (
        f"Tickers: {tickers_str}. Provide JSON array exactly matching:\n"
        '[{"ticker":"MSFT","as_of_et":"YYYY-MM-DD HH:MM ET","price":412.3,"support":398.0,"resistance":430.0,"dma20":405.2,"dma50":392.8}]\n\n'
        "Rules:\n"
        "- Verify each ticker's most recent trading price from the freshest available sources.\n"
        "- Include as_of_et for each ticker.\n"
        "- If you cannot confidently verify price, omit that ticker from the array.\n"
        "- support/resistance should be meaningful swing levels.\n"
        "- dma20/dma50 are the 20/50-day moving averages.\n"
        "- All numeric fields rounded to 1 decimal.\n"
        "Return JSON only."
    )
    payload = _perplexity_json_call(
        _SWINGS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="swings_desk_levels",
        temperature=0.2,
    )
    if not isinstance(payload, list):
        return []
    levels = []
    now_label = _options_as_of_et()
    for item in payload:
        if not isinstance(item, dict):
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        price = _coerce_float(item.get("price"))
        if not ticker or price is None:
            continue
        support = _coerce_float(item.get("support"))
        resistance = _coerce_float(item.get("resistance"))
        dma20 = _coerce_float(item.get("dma20"))
        dma50 = _coerce_float(item.get("dma50"))
        bounds = (price * 0.8, price * 1.2)
        for value in (support, resistance, dma20, dma50):
            if value is None:
                continue
            if not (bounds[0] <= value <= bounds[1]):
                ticker = ""
                break
        if not ticker:
            continue
        levels.append(
            {
                "ticker": ticker,
                "as_of_et": (item.get("as_of_et") or now_label).strip() or now_label,
                "price": round(price, 1),
                "support": support,
                "resistance": resistance,
                "dma20": dma20,
                "dma50": dma50,
            }
        )
    return levels


def swings_plans(candidates: dict, levels: list[dict]) -> list[dict]:
    if not levels:
        return []
    tickers = [level.get("ticker") for level in levels if level.get("ticker")]
    tickers = [t for t in tickers if t]
    if not tickers:
        return []
    levels_json = json.dumps(levels, separators=(",", ":"))
    user_prompt = (
        f"You are generating swing-trade plans for: {', '.join(tickers)}.\n"
        "Use the provided verified levels data below:\n"
        f"{levels_json}\n\n"
        "Return JSON ONLY, one object per ticker, matching:\n"
        "[\n"
        "  {\n"
        '    "ticker": "MSFT",\n'
        '    "direction": "LONG" | "SHORT",\n'
        '    "thesis": "Trend continuation after healthy pullback",\n'
        '    "entry_zone": "400–405",\n'
        '    "stop": "Below 392",\n'
        '    "targets": ["425", "440"],\n'
        '    "risk_reward": "1:2.5",\n'
        '    "time_horizon": "1–3 weeks",\n'
        '    "confirm_on_chart": ["Higher low structure","20 DMA reclaim","Volume expansion"],\n'
        '    "avoid_if": ["Break of 50 DMA","Broad market risk-off"]\n'
        "  }\n"
        "]\n\n"
        "Rules:\n"
        "- Keep plans concise and executable.\n"
        "- Reference the provided levels; do not invent new ones.\n"
    )
    payload = _perplexity_json_call(
        _SWINGS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="swings_desk_plan",
        temperature=0.2,
    )
    if not isinstance(payload, list):
        return []
    levels_map = {level["ticker"]: level for level in levels if level.get("ticker")}
    candidate_map = {}
    if isinstance(candidates, dict):
        for item in candidates.get("candidates", []):
            if isinstance(item, dict):
                ticker = _sanitize_options_ticker(item.get("ticker"))
                if ticker:
                    candidate_map[ticker] = (item.get("direction") or "").upper()
    plans = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        if not ticker or ticker not in levels_map:
            continue
        direction = (item.get("direction") or candidate_map.get(ticker) or "").upper()
        if direction not in {"LONG", "SHORT"}:
            continue
        plans.append(
            {
                "ticker": ticker,
                "direction": direction,
                "thesis": (item.get("thesis") or "").strip(),
                "entry_zone": (item.get("entry_zone") or "").strip(),
                "stop": (item.get("stop") or "").strip(),
                "targets": item.get("targets") if isinstance(item.get("targets"), list) else [],
                "risk_reward": (item.get("risk_reward") or "").strip(),
                "time_horizon": (item.get("time_horizon") or "").strip(),
                "confirm_on_chart": item.get("confirm_on_chart") if isinstance(item.get("confirm_on_chart"), list) else [],
                "avoid_if": item.get("avoid_if") if isinstance(item.get("avoid_if"), list) else [],
            }
        )
        if len(plans) >= DESK_CONFIGS["swing"]["ticker_count"]:
            break
    return plans


def _desk_market_regime(summary: str, long_watch: list[dict], short_watch: list[dict]) -> str:
    lowered = (summary or "").lower()
    if "markets are closed" in lowered or "extended hours" in lowered:
        return "Neutral"
    risk_on_markers = (
        "risk-on",
        "breadth improved",
        "leadership broadened",
        "buyers in control",
        "strength in cyclicals",
        "uptrend",
        "bullish",
        "constructive",
    )
    risk_off_markers = (
        "risk-off",
        "defensive leadership",
        "sellers in control",
        "flight to safety",
        "pressure on cyclicals",
        "downtrend",
        "bearish",
        "cautious",
    )
    risk_on_score = sum(1 for marker in risk_on_markers if marker in lowered)
    risk_off_score = sum(1 for marker in risk_off_markers if marker in lowered)
    if len(long_watch) >= 2 and not short_watch:
        risk_on_score += 1
    if len(short_watch) >= 2 and not long_watch:
        risk_off_score += 1
    if risk_on_score > risk_off_score:
        return "Risk-on"
    if risk_off_score > risk_on_score:
        return "Risk-off"
    return "Neutral"


def _desk_market_bullets(summary: str, long_watch: list[dict], short_watch: list[dict]) -> list[str]:
    bullets: list[str] = []
    # Protect common abbreviations before splitting on sentence-ending
    # punctuation so that "U.S." / "S&P." etc. are not treated as
    # sentence boundaries (mirrors the frontend splitSummary logic).
    _abbr_tokens = [
        ("__US__", "U.S."), ("__UK__", "U.K."), ("__EU__", "E.U."),
        ("__SP__", "S&P."), ("__EG__", "e.g."), ("__IE__", "i.e."),
        ("__AM_LOWER_DOT__", "a.m."), ("__PM_LOWER_DOT__", "p.m."),
        ("__AM_UPPER_DOT__", "A.M."), ("__PM_UPPER_DOT__", "P.M."),
        ("__AM_LOWER__", "a.m"), ("__PM_LOWER__", "p.m"),
        ("__AM_UPPER__", "A.M"), ("__PM_UPPER__", "P.M"),
        ("__DR__", "Dr."), ("__MR__", "Mr."), ("__MS__", "Ms."),
        ("__MRS__", "Mrs."),
        ("__JAN__", "Jan."), ("__FEB__", "Feb."), ("__MAR__", "Mar."),
        ("__APR__", "Apr."), ("__JUN__", "Jun."), ("__JUL__", "Jul."),
        ("__AUG__", "Aug."), ("__SEP__", "Sep."), ("__SEPT__", "Sept."),
        ("__OCT__", "Oct."), ("__NOV__", "Nov."), ("__DEC__", "Dec."),
    ]
    safe_text = re.sub(r"(\d)\.(\d)", r"\1__DECIMAL__\2", summary or "")
    for token, abbr in _abbr_tokens:
        safe_text = safe_text.replace(abbr, token)
    def _restore_abbr(s: str) -> str:
        for token, abbr in _abbr_tokens:
            s = s.replace(token, abbr)
        return s.replace("__DECIMAL__", ".")
    parts = re.split(r"(?<=[.!?])\s+|[;\n]+", safe_text)
    for part in [_restore_abbr(p) for p in parts]:
        cleaned = _strip_citations(part or "").strip(" -•")
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        if not cleaned:
            continue
        if cleaned not in bullets:
            bullets.append(cleaned)
        if len(bullets) >= 3:
            return bullets
    if long_watch:
        strength = ", ".join(item.get("ticker") for item in long_watch[:2] if item.get("ticker"))
        if strength:
            bullets.append(f"Strength watch: {strength}")
    if short_watch and len(bullets) < 3:
        weakness = ", ".join(item.get("ticker") for item in short_watch[:2] if item.get("ticker"))
        if weakness:
            bullets.append(f"Weakness watch: {weakness}")
    return bullets[:3]


def _desk_market_notes(summary: str, long_watch: list[dict], short_watch: list[dict], wealth_profile: str | None = None) -> str:
    profile_value = (wealth_profile or "foundation").strip().lower() or "foundation"
    if profile_value == "foundation":
        strength_label = "Areas of strength"
        weakness_label = "Areas to be careful around"
    else:
        strength_label = "Leadership watch"
        weakness_label = "Weakness watch"
    note_parts: list[str] = []
    if long_watch:
        strength = ", ".join(item.get("ticker") for item in long_watch[:3] if item.get("ticker"))
        if strength:
            note_parts.append(f"{strength_label}: {strength}.")
    if short_watch:
        weakness = ", ".join(item.get("ticker") for item in short_watch[:3] if item.get("ticker"))
        if weakness:
            note_parts.append(f"{weakness_label}: {weakness}.")
    if note_parts:
        return " ".join(note_parts)
    return _strip_citations(summary or "")


def _shared_desk_market_context(
    wealth_profile: str | None,
) -> dict:
    profile_value = (wealth_profile or "foundation").strip().lower() or "foundation"
    # Read-only: desks consume whatever Market Pulse data the Dashboard has
    # already cached.  They never trigger a fresh Perplexity call — only the
    # Dashboard page load (or admin preload) refreshes Market Pulse.  This
    # avoids surprise API costs and keeps desk loads fast.
    #
    # Market Pulse is stored with empty tickers (the Dashboard doesn't pass
    # holdings), so we always look up with "" regardless of which desk
    # tickers the caller has.
    brief = cached_daily_wealth_brief(profile_value, "")
    if not isinstance(brief, dict):
        # Try stale cache — better to show slightly old context than trigger
        # a fresh AI call or show the generic placeholder.
        key = wealth_brief_cache_key(profile_value, "")
        brief = cached_brief_snapshot_allow_stale(key)
    if not isinstance(brief, dict):
        brief = {
            "summary": "Mixed signals; stay diversified while fresh market context loads.",
            "long_watch": [],
            "short_watch": [],
            "as_of_et": datetime.now(ET_ZONE).strftime("%Y-%m-%d"),
        }
    normalized = _normalize_market_pulse(brief)
    summary = _strip_citations(normalized.get("summary") or "")
    long_watch = normalized.get("long_watch") or []
    short_watch = normalized.get("short_watch") or []
    market_snapshot = {
        "regime": _desk_market_regime(summary, long_watch, short_watch),
        "macro_bullets": _desk_market_bullets(summary, long_watch, short_watch),
        "notes": _desk_market_notes(summary, long_watch, short_watch, wealth_profile=profile_value),
    }
    return {
        "as_of_et": (normalized.get("as_of_et") or datetime.now(ET_ZONE).strftime("%Y-%m-%d")).strip(),
        "summary": summary,
        "market_snapshot": market_snapshot,
    }


def swings_watchlist_updates(watchlist: list[str], market_context_summary: str | None = None) -> dict:
    clean = [_sanitize_options_ticker(t) for t in watchlist]
    clean = [t for t in clean if t]
    if not clean:
        return {"as_of_et": _options_as_of_et(), "updates": []}
    tickers_str = ", ".join(clean)
    context_block = f"Shared market context: {market_context_summary.strip()}\n\n" if (market_context_summary or "").strip() else ""
    user_prompt = (
        "Task: Provide swing-style updates for the user's watchlist.\n\n"
        f"{context_block}"
        f"Watchlist: {tickers_str}\n\n"
        "For each ticker:\n"
        "- Bias: Bullish, Bearish, or Neutral\n"
        "- One key level to watch\n"
        "- Nearest support level (numeric, e.g. 195.0)\n"
        "- Nearest resistance level (numeric, e.g. 210.0)\n"
        "- One short sharp note (max 8 words — punchy, no filler)\n\n"
        "Return JSON only:\n"
        "{\n"
        '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
        '  "updates": [\n'
        '    {\n'
        '      "ticker": "AAPL",\n'
        '      "bias": "BULLISH" | "BEARISH" | "NEUTRAL",\n'
        '      "key_level": "195 support",\n'
        '      "support": 195.0,\n'
        '      "resistance": 210.0,\n'
        '      "note": "Holding rising support, vol rising.",\n'
        '      "confidence": 0.62\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )
    payload = _perplexity_json_call(
        _SWINGS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="swings_desk_watchlist_updates",
        temperature=0.2,
    )
    def _filter_updates(raw_payload: dict) -> tuple[list[dict], dict, str]:
        if "updates" not in raw_payload:
            if all(key in raw_payload for key in ("ticker", "bias", "key_level", "note")):
                raw_payload = {
                    "as_of_et": raw_payload.get("as_of_et") or _options_as_of_et(),
                    "updates": [raw_payload],
                }
        updates = raw_payload.get("updates") if isinstance(raw_payload.get("updates"), list) else []
        if _ai_logging_enabled():
            _ai_log_info(
                "swings watchlist raw counts updates=%s keys=%s",
                len(updates),
                sorted(raw_payload.keys()),
            )
        used_watchlist = {t for t in clean}
        wu_seen: set[str] = set()
        filtered = []
        rejects = {"not_dict": 0, "bad_ticker": 0, "bad_bias": 0, "not_in_watchlist": 0, "duplicate": 0}
        for item in updates:
            if not isinstance(item, dict):
                rejects["not_dict"] += 1
                continue
            ticker = _sanitize_options_ticker(item.get("ticker"))
            bias = (item.get("bias") or "").upper().strip()
            if not ticker or bias not in {"BULLISH", "BEARISH", "NEUTRAL"}:
                if not ticker:
                    rejects["bad_ticker"] += 1
                else:
                    rejects["bad_bias"] += 1
                continue
            if ticker not in used_watchlist:
                rejects["not_in_watchlist"] += 1
                continue
            if ticker in wu_seen:
                rejects["duplicate"] += 1
                continue
            wu_seen.add(ticker)
            support = _coerce_float(item.get("support"))
            resistance = _coerce_float(item.get("resistance"))
            # Basic validation: support < resistance, both positive
            if support is not None and resistance is not None:
                if support >= resistance or support <= 0 or resistance <= 0:
                    support = None
                    resistance = None
            elif support is not None or resistance is not None:
                # Need both or neither for position sizing
                support = None
                resistance = None
            filtered.append(
                {
                    "ticker": ticker,
                    "bias": bias,
                    "key_level": _sanitize_desk_text(item.get("key_level") or ""),
                    "support": support,
                    "resistance": resistance,
                    "note": _sanitize_desk_catalyst(item.get("note") or ""),
                    "confidence": _coerce_confidence(item.get("confidence")),
                }
            )
        return filtered, rejects, (raw_payload.get("as_of_et") or _options_as_of_et()).strip()

    if isinstance(payload, list):
        payload = {"as_of_et": _options_as_of_et(), "updates": payload}
    if not isinstance(payload, dict):
        if _ai_logging_enabled():
            _ai_log_info("swings watchlist payload invalid type=%s", type(payload).__name__)
        payload = {}

    filtered_updates, update_rejects, as_of_et = _filter_updates(payload)

    if not filtered_updates and clean:
        repair_user = (
            "Return JSON only with one update per ticker in the watchlist. "
            "No commentary, no prose, no markdown. "
            "Watchlist: "
            f"{tickers_str}\n\n"
            "Return JSON only:\n"
            "{\n"
            '  "as_of_et": "YYYY-MM-DD HH:MM ET",\n'
            '  "updates": [\n'
            '    {"ticker":"AAPL","bias":"BULLISH","key_level":"195 support","support":195.0,"resistance":210.0,"note":"Holding rising support, vol rising.","confidence":0.62}\n'
            "  ]\n"
            "}"
        )
        repair_payload = _perplexity_json_call(
            _SWINGS_DESK_SYSTEM_PROMPT,
            repair_user,
            source="swings_desk_watchlist_updates_repair",
            temperature=0.2,
        )
        if isinstance(repair_payload, list):
            repair_payload = {"as_of_et": _options_as_of_et(), "updates": repair_payload}
        if isinstance(repair_payload, dict):
            filtered_updates, update_rejects, as_of_et = _filter_updates(repair_payload)

    if _ai_logging_enabled():
        _ai_log_info(
            "swings watchlist filtered updates=%s update_rejects=%s",
            len(filtered_updates),
            update_rejects,
        )
    return {
        "as_of_et": as_of_et,
        "updates": filtered_updates,
    }

def swings_desk_snapshot(
    force: bool = False,
    watchlist: list[str] | None = None,
    cache_only: bool = False,
    preserve_cached_on_failure: bool = False,
) -> dict:
    watchlist_key = ",".join(_sanitize_options_ticker(t) for t in (watchlist or []) if _sanitize_options_ticker(t))
    cache_key = f"swings_overview_v1:{watchlist_key or 'none'}"
    previous_cached = (
        _cached_desk_snapshot_allow_stale(_SWINGS_DESK_V1_CACHE, cache_key)
        if force and preserve_cached_on_failure
        else None
    )
    market_context = _shared_desk_market_context("operator")
    now = time.time()
    ttl = _desk_cache_ttl("SWING_DESK_CACHE", DESK_CONFIGS["swing"]["cache_ttl"])
    cached = _SWINGS_DESK_V1_CACHE.get(cache_key)
    if cached:
        cached_payload = dict(cached[1])
        cached_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
        cache_age = now - cached[0]
        cache_valid = ttl > 0 and cache_age < ttl
        if cache_only:
            return {**cached_payload, "_cache_hit": True, "_cache_age": cache_age}
        if not force and cache_valid:
            return cached_payload
    if not force:
        file_cached = _read_desk_file_entry(cache_key, ttl)
        if file_cached:
            cached_payload = dict(file_cached[1])
            cached_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
            cache_age = now - file_cached[0]
            if cache_only:
                return {**cached_payload, "_cache_hit": True, "_cache_age": cache_age}
            return cached_payload
    if cache_only:
        return {
            "as_of_et": market_context.get("as_of_et") or _options_as_of_et(),
            "market_snapshot": market_context.get("market_snapshot") or {},
            "watchlist_updates": [],
            "ai_suggestions": [],
            "_cache_hit": False,
        }
    if not _sonar_configured_for_wealth():
        if _ai_logging_enabled():
            _ai_log_info("swings desk skipped: sonar not configured")
        return {
            "as_of_et": market_context.get("as_of_et") or _options_as_of_et(),
            "market_snapshot": market_context.get("market_snapshot") or {},
            "watchlist_updates": [],
            "ai_suggestions": [],
        }
    watchlist_updates = {}
    if watchlist:
        watch_key = ",".join(_sanitize_options_ticker(t) for t in watchlist if _sanitize_options_ticker(t))
        cached_watch = _SWINGS_WATCHLIST_CACHE.get(watch_key)
        if not force and ttl > 0 and cached_watch and (now - cached_watch[0]) < ttl:
            watchlist_updates = cached_watch[1]
        else:
            watchlist_updates = swings_watchlist_updates(
                watchlist,
                market_context_summary=market_context.get("summary"),
            )
            if ttl > 0:
                _SWINGS_WATCHLIST_CACHE[watch_key] = (now, watchlist_updates)
        if _ai_logging_enabled():
            _ai_log_info(
                "swings watchlist updates=%s",
                len(watchlist_updates.get("updates") or []),
            )
    # Position sizing now uses Pal suggests tickers (via _AI_WATCHLIST_CACHE
    # in routes.py) instead of a separate AI call.  ai_suggestions is kept as
    # an empty list for backward compatibility.
    if _ai_logging_enabled() and not (watchlist_updates.get("updates") or []):
        _ai_log_info("swings desk empty response watchlist_updates=0")
    as_of = watchlist_updates.get("as_of_et") or _options_as_of_et()
    payload = {
        "as_of_et": as_of,
        "market_snapshot": market_context.get("market_snapshot") or {},
        "watchlist_updates": watchlist_updates.get("updates") or [],
        "ai_suggestions": [],
    }
    if force and preserve_cached_on_failure and previous_cached and not _swings_payload_is_usable(payload):
        prev_ts, prev_payload = previous_cached
        restored_payload = dict(prev_payload) if isinstance(prev_payload, dict) else prev_payload
        if isinstance(restored_payload, dict):
            restored_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
        _SWINGS_DESK_V1_CACHE[cache_key] = (prev_ts, restored_payload)
        _write_desk_file_entry(cache_key, restored_payload, timestamp=prev_ts)
        return restored_payload
    if ttl > 0:
        _SWINGS_DESK_V1_CACHE[cache_key] = (now, payload)
        _write_desk_file_entry(cache_key, payload)
    return payload


def investments_desk_snapshot(
    force: bool = False,
    watchlist: list[str] | None = None,
    portfolio_capital: float | None = None,
    risk_appetite: str | None = None,
    wealth_profile: str | None = None,
    cache_only: bool = False,
    preserve_cached_on_failure: bool = False,
) -> dict:
    holdings = watchlist or []
    holdings_clean = [_sanitize_options_ticker(t) for t in holdings]
    holdings_clean = [t for t in holdings_clean if t]
    holdings_str = ", ".join(holdings_clean) if holdings_clean else "none"
    cap_key = f"{round(portfolio_capital, 2)}" if isinstance(portfolio_capital, (int, float)) else "none"
    risk_key = (risk_appetite or "none").strip().lower() or "none"
    profile_key = (wealth_profile or "foundation").strip().lower() or "foundation"
    # Profile excluded from cache key — AI prompt is identical for all profiles.
    # The market_snapshot (which has profile-specific labels) is injected fresh on
    # every access, so a single cached AI response serves both profiles.
    cache_key = f"investments_overview_v2:{holdings_str or 'none'}:{cap_key}:{risk_key}"
    previous_cached = (
        _cached_desk_snapshot_allow_stale(_INVESTMENTS_DESK_V1_CACHE, cache_key)
        if force and preserve_cached_on_failure
        else None
    )
    if _ai_logging_enabled():
        _ai_log_info(
            "investments desk request profile=%s holdings=%s capital=%s risk=%s cache_key=%s",
            profile_key,
            holdings_str,
            cap_key,
            risk_key,
            cache_key,
        )
    market_context = _shared_desk_market_context(profile_key)
    now = time.time()
    ttl = _desk_cache_ttl("INVESTMENT_DESK_CACHE", DESK_CONFIGS["long"]["cache_ttl"])
    cached = _INVESTMENTS_DESK_V1_CACHE.get(cache_key)
    if cached:
        cached_payload = dict(cached[1])
        cached_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
        cache_age = now - cached[0]
        cache_valid = ttl > 0 and cache_age < ttl
        if cache_only:
            cached_payload["_cache_hit"] = True
            cached_payload["_cache_age"] = cache_age
            return cached_payload
        if not force and cache_valid:
            return cached_payload
    if not force:
        file_cached = _read_desk_file_entry(cache_key, ttl)
        if file_cached:
            cached_payload = dict(file_cached[1])
            cached_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
            cache_age = now - file_cached[0]
            if cache_only:
                cached_payload["_cache_hit"] = True
                cached_payload["_cache_age"] = cache_age
                return cached_payload
            return cached_payload

    def _minimal_snapshot() -> dict:
        return {
            "as_of_et": market_context.get("as_of_et") or datetime.now(ET_ZONE).strftime("%Y-%m-%d"),
            "market_snapshot": market_context.get("market_snapshot")
            or {
                "regime": "Neutral",
                "macro_bullets": ["Mixed signals; prioritize diversification"],
                "notes": "No fresh macro context available; defaulting to a balanced view.",
            },
            "holdings": [],
            "allocation": {
                "biases": [
                    {"asset": "US Equities", "bias": "Neutral"},
                    {"asset": "International", "bias": "Neutral"},
                    {"asset": "Bonds", "bias": "Neutral"},
                    {"asset": "Cash", "bias": "Moderate"},
                ],
                "rationale": "If live macro context cannot be verified, default to diversified neutrality and focus on risk control.",
            },
        }

    if cache_only:
        minimal = _minimal_snapshot()
        minimal["_cache_hit"] = False
        return minimal

    if not _sonar_configured_for_wealth():
        if _ai_logging_enabled():
            _ai_log_info("investments desk skipped: sonar not configured")
        return _minimal_snapshot()

    context_bits = [f"User holdings: {holdings_str}"]
    if market_context.get("summary"):
        context_bits.append(f"Shared market context: {market_context.get('summary')}")
    if portfolio_capital:
        context_bits.append(f"Portfolio capital: ${portfolio_capital:,.0f}")
    if risk_appetite:
        context_bits.append(f"Risk/goal: {risk_appetite}")
    user_prompt = (
        "\n".join(context_bits)
        + "\n\n"
        "Tasks:\n"
        "1) Provide allocation guidance.\n"
        "2) For each holding, recommend an action (hold, trim, rebalance, etc.) with a short sharp note (max 10 words, combine rationale and risk).\n\n"
        "Return JSON only matching:\n"
        "{\n"
        '  "as_of_et": "YYYY-MM-DD",\n'
        '  "sections": {\n'
        '    "holdings": {\n'
        '      "enabled": true,\n'
        '      "items": [\n'
        '        {\n'
        '          "ticker": "AAPL",\n'
        '          "action": "HOLD" | "ADD_SLOWLY" | "TRIM" | "REBALANCE" | "WATCH",\n'
        '          "note": "1 short sharp sentence combining rationale and risk",\n'
        '          "confidence": 0.64\n'
        "        }\n"
        "      ]\n"
        "    },\n"
        '    "allocation": {\n'
        '      "enabled": true,\n'
        '      "biases": [\n'
        '        {"asset":"US Equities","bias":"Neutral"},\n'
        '        {"asset":"International","bias":"Neutral"},\n'
        '        {"asset":"Bonds","bias":"Overweight"},\n'
        '        {"asset":"Cash","bias":"Neutral"}\n'
        "      ],\n"
        '      "rationale": "1–2 sentences"\n'
        "    }\n"
        "  }\n"
        "}"
    )

    payload = _perplexity_json_call(
        _INVESTMENTS_DESK_SYSTEM_PROMPT,
        user_prompt,
        source="investments_desk_overview",
        temperature=DESK_CONFIGS["long"]["temperature"],
        skip_repair_if_keys={"sections", "holdings", "allocation", "items", "biases", "rationale", "enabled"},
    )
    if not isinstance(payload, dict):
        if _ai_logging_enabled():
            _ai_log_info("investments payload invalid type=%s", type(payload).__name__)
        payload = {}

    raw_top_keys = list(payload.keys()) if isinstance(payload, dict) else []
    has_sections = isinstance(payload.get("sections"), dict) if isinstance(payload, dict) else False
    holdings_input_count = len(holdings_clean)
    holdings_updates = []
    allocation_section = {}
    sections = {}
    as_of_et = payload.get("as_of_et") if isinstance(payload, dict) else None
    repair_attempted = False

    if isinstance(payload, dict) and isinstance(payload.get("sections"), dict):
        sections = payload.get("sections") or {}
        if isinstance(sections.get("holdings"), dict) and isinstance(sections.get("holdings", {}).get("items"), list):
            holdings_updates = sections.get("holdings", {}).get("items") or []
        if isinstance(sections.get("allocation"), dict):
            allocation_section = sections.get("allocation") or {}
    else:
        if isinstance(payload.get("allocation"), dict):
            allocation_section = payload.get("allocation") or {}
        if isinstance(payload.get("holdings_updates"), list):
            holdings_updates = payload.get("holdings_updates") or []
        elif isinstance(payload.get("holdings"), dict) and isinstance(payload.get("holdings", {}).get("items"), list):
            holdings_updates = payload.get("holdings", {}).get("items") or []
        elif isinstance(payload.get("items"), list):
            holdings_updates = payload.get("items") or []
        sections = {
            "holdings": {"items": holdings_updates},
            "allocation": allocation_section or {},
        }

    # ── Holdings repair: 1 direct call with relaxed schema (no internal
    #    repair doubling).  Asks for just holdings, simpler format.
    def _extract_holdings_from(raw_payload) -> list:
        """Pull holdings items from various response shapes."""
        if isinstance(raw_payload, list):
            return raw_payload
        if not isinstance(raw_payload, dict):
            return []
        for key in ("holdings_updates", "items"):
            if isinstance(raw_payload.get(key), list):
                return raw_payload[key]
        h = raw_payload.get("holdings")
        if isinstance(h, dict) and isinstance(h.get("items"), list):
            return h["items"]
        if raw_payload.get("ticker"):
            return [raw_payload]
        return []

    if holdings_clean and not holdings_updates:
        repair_attempted = True
        repair_user = (
            f"Holdings: {holdings_str}. For each, return ticker and action.\n"
            "Return JSON only:\n"
            '{"holdings_updates":[\n'
            '  {"ticker":"AAPL","action":"HOLD","note":"short sharp note combining reason and risk","confidence":0.6}\n'
            "]}"
        )
        repair_messages = [{"role": "system", "content": _INVESTMENTS_DESK_SYSTEM_PROMPT}, {"role": "user", "content": repair_user}]
        repair_raw = _perplexity_chat(
            repair_messages,
            model=_perplexity_default_model(),
            temperature=DESK_CONFIGS["long"]["temperature"],
            source="investments_desk_holdings_repair",
        )
        _ai_log_snippet("investments holdings repair", repair_raw)
        repair_payload = _parse_json_payload(repair_raw)
        if not as_of_et and isinstance(repair_payload, dict):
            as_of_et = repair_payload.get("as_of_et")
        holdings_updates = _extract_holdings_from(repair_payload)
        if isinstance(sections.get("holdings"), dict):
            sections["holdings"]["items"] = holdings_updates

    # ── Holdings last-resort: even simpler — just ticker + action, reason
    #    and risk_note are optional.  Single direct call.
    if holdings_clean and not holdings_updates:
        repair_attempted = True
        fallback_user = (
            f"Return one JSON object per ticker. Holdings: {holdings_str}.\n"
            "Minimal format, no prose:\n"
            '[{"ticker":"AAPL","action":"HOLD"}]'
        )
        fallback_messages = [{"role": "system", "content": _INVESTMENTS_DESK_SYSTEM_PROMPT}, {"role": "user", "content": fallback_user}]
        fallback_raw = _perplexity_chat(
            fallback_messages,
            model=_perplexity_default_model(),
            temperature=DESK_CONFIGS["long"]["temperature"],
            source="investments_desk_holdings_fallback",
        )
        _ai_log_snippet("investments holdings fallback", fallback_raw)
        fallback_payload = _parse_json_payload(fallback_raw)
        if not as_of_et and isinstance(fallback_payload, dict):
            as_of_et = fallback_payload.get("as_of_et")
        holdings_updates = _extract_holdings_from(fallback_payload)
        if isinstance(sections.get("holdings"), dict):
            sections["holdings"]["items"] = holdings_updates

    # ── Allocation repair: single direct call if main response missed it.
    allocation_missing = False
    if not allocation_section:
        allocation_missing = True
    else:
        biases = allocation_section.get("biases")
        if not biases and isinstance(allocation_section.get("allocation"), list):
            biases = allocation_section.get("allocation")
        if not biases and not allocation_section.get("rationale"):
            allocation_missing = True

    if allocation_missing:
        repair_attempted = True
        allocation_user = (
            "Return allocation biases only. JSON only:\n"
            '{"allocation":{"biases":[\n'
            '  {"asset":"US Equities","bias":"Neutral"},\n'
            '  {"asset":"International","bias":"Neutral"},\n'
            '  {"asset":"Bonds","bias":"Neutral"},\n'
            '  {"asset":"Cash","bias":"Neutral"}\n'
            '],"rationale":"1–2 sentences"}}'
        )
        alloc_messages = [{"role": "system", "content": _INVESTMENTS_DESK_SYSTEM_PROMPT}, {"role": "user", "content": allocation_user}]
        alloc_raw = _perplexity_chat(
            alloc_messages,
            model=_perplexity_default_model(),
            temperature=DESK_CONFIGS["long"]["temperature"],
            source="investments_desk_allocation_repair",
        )
        _ai_log_snippet("investments allocation repair", alloc_raw)
        allocation_payload = _parse_json_payload(alloc_raw)
        if isinstance(allocation_payload, str) and _looks_like_refusal(allocation_payload):
            allocation_payload = {}
        if isinstance(allocation_payload, dict):
            if not as_of_et:
                as_of_et = allocation_payload.get("as_of_et") or as_of_et
            if isinstance(allocation_payload.get("allocation"), dict):
                allocation_section = allocation_payload.get("allocation") or {}
            elif isinstance(allocation_payload.get("biases"), list):
                allocation_section = {
                    "biases": allocation_payload.get("biases") or [],
                    "rationale": allocation_payload.get("rationale") or "",
                }
        if not allocation_section:
            allocation_section = {
                "biases": [
                    {"asset": "US Equities", "bias": "Neutral"},
                    {"asset": "International", "bias": "Neutral"},
                    {"asset": "Bonds", "bias": "Neutral"},
                    {"asset": "Cash", "bias": "Neutral"},
                ],
                "rationale": "Defaulting to a balanced view while fresh allocation context loads.",
            }
        if isinstance(sections.get("allocation"), dict):
            sections["allocation"] = allocation_section

    if _ai_logging_enabled():
        _ai_log_info(
            "investments normalize raw_top_keys=%s has_sections=%s holdings_input_count=%s holdings_updates_count=%s repair_attempted=%s",
            raw_top_keys,
            has_sections,
            holdings_input_count,
            len(holdings_updates),
            repair_attempted,
        )
        _ai_log_info(
            "investments sections keys=%s market_type=%s holdings_type=%s allocation_type=%s",
            list(sections.keys()) if isinstance(sections, dict) else [],
            type(sections.get("market_snapshot")).__name__,
            type(sections.get("holdings")).__name__,
            type(sections.get("allocation")).__name__,
        )
        if holdings_clean and not holdings_updates:
            _ai_log_info("investments fallback empty holdings updates after repair holdings=%s", holdings_str)

    holdings_section = sections.get("holdings") if isinstance(sections.get("holdings"), dict) else {}
    allocation_section = sections.get("allocation") if isinstance(sections.get("allocation"), dict) else {}

    if _ai_logging_enabled() and not allocation_section and not holdings_updates:
        _ai_log_info(
            "investments fallback empty sections raw_top_keys=%s holdings_input_count=%s market_context_present=%s",
            raw_top_keys,
            holdings_input_count,
            bool(market_context.get("summary") or market_context.get("market_snapshot")),
        )
    if _ai_logging_enabled():
        _ai_log_info(
            "investments market_context regime=%s macro_bullets=%s",
            (market_context.get("market_snapshot") or {}).get("regime"),
            len((market_context.get("market_snapshot") or {}).get("macro_bullets") or []),
        )
    items = holdings_section.get("items") if isinstance(holdings_section.get("items"), list) else []
    filtered_items = []
    inv_seen: set[str] = set()
    item_rejects = {"not_dict": 0, "bad_ticker": 0, "bad_action": 0, "not_in_holdings": 0, "duplicate": 0}
    holdings_set = set(holdings_clean)
    for item in items:
        if not isinstance(item, dict):
            item_rejects["not_dict"] += 1
            continue
        ticker = _sanitize_options_ticker(item.get("ticker"))
        action = (item.get("action") or "").upper().strip()
        if not ticker or action not in {"HOLD", "ADD_SLOWLY", "TRIM", "REBALANCE", "WATCH"}:
            if not ticker:
                item_rejects["bad_ticker"] += 1
            else:
                item_rejects["bad_action"] += 1
            continue
        if holdings_set and ticker not in holdings_set:
            item_rejects["not_in_holdings"] += 1
            continue
        if ticker in inv_seen:
            item_rejects["duplicate"] += 1
            continue
        inv_seen.add(ticker)
        # Merge reason + risk_note into a single "note" field.
        # Accept "note" directly, or fall back to combining legacy fields.
        raw_note = (item.get("note") or "").strip()
        if not raw_note:
            reason = (item.get("reason") or "").strip()
            risk = (item.get("risk_note") or "").strip()
            if reason and risk:
                raw_note = f"{reason} Risk: {risk}"
            else:
                raw_note = reason or risk
        filtered_items.append(
            {
                "ticker": ticker,
                "action": action,
                "note": _sanitize_desk_catalyst(raw_note),
                "confidence": _coerce_confidence(item.get("confidence")),
            }
        )
        if len(filtered_items) >= DESK_CONFIGS["long"]["ticker_count"]:
            break
    biases = allocation_section.get("biases") if isinstance(allocation_section.get("biases"), list) else []
    if not biases and isinstance(allocation_section.get("allocation"), list):
        biases = allocation_section.get("allocation") or []
    filtered_biases = []
    for item in biases:
        if not isinstance(item, dict):
            continue
        asset = (item.get("asset") or "").strip()
        bias = (item.get("bias") or "").strip()
        if not asset or not bias:
            continue
        filtered_biases.append({"asset": asset, "bias": bias})
    if _ai_logging_enabled():
        _ai_log_info(
            "investments allocation biases=%s rationale_present=%s",
            len(filtered_biases),
            bool(allocation_section.get("rationale")),
        )

    result = {
        "as_of_et": (as_of_et or market_context.get("as_of_et") or datetime.now(ET_ZONE).strftime("%Y-%m-%d")).strip(),
        "market_snapshot": market_context.get("market_snapshot")
        or {
            "regime": "Neutral",
            "macro_bullets": [],
            "notes": "",
        },
        "holdings": filtered_items,
        "allocation": {
            "biases": filtered_biases[:4],
            "rationale": _sanitize_desk_text(allocation_section.get("rationale") or ""),
        },
    }
    profile = (wealth_profile or "foundation").strip().lower()
    if profile == "foundation":
        disclosures = notable_disclosures(limit=5)
        if disclosures.get("enabled"):
            result["notable_disclosures"] = {
                "enabled": True,
                "as_of_et": result.get("as_of_et"),
                "items": disclosures.get("items", [])[:5],
            }
    if _ai_logging_enabled():
        _ai_log_info(
            "investments parsed holdings=%s rejects=%s macro_bullets=%s biases=%s market_keys=%s allocation_keys=%s",
            len(filtered_items),
            item_rejects,
            len((result.get("market_snapshot") or {}).get("macro_bullets") or []),
            len(result["allocation"].get("biases") or []),
            sorted((result.get("market_snapshot") or {}).keys()),
            sorted(allocation_section.keys()) if isinstance(allocation_section, dict) else type(allocation_section).__name__,
        )
    if force and preserve_cached_on_failure and previous_cached and not _investments_payload_is_usable(result):
        prev_ts, prev_payload = previous_cached
        restored_payload = dict(prev_payload) if isinstance(prev_payload, dict) else prev_payload
        if isinstance(restored_payload, dict):
            restored_payload["market_snapshot"] = market_context.get("market_snapshot") or {}
        _INVESTMENTS_DESK_V1_CACHE[cache_key] = (prev_ts, restored_payload)
        _write_desk_file_entry(cache_key, restored_payload, timestamp=prev_ts)
        return restored_payload
    if ttl > 0:
        _INVESTMENTS_DESK_V1_CACHE[cache_key] = (now, result)
        _write_desk_file_entry(cache_key, result)
    return result

def watchlist_discovery_seed(mode: str) -> list[str]:
    mode_value = (mode or "").strip().lower()
    if mode_value == "swing":
        return ["SPY", "QQQ", "IWM", "SMH", "NVDA", "TSLA", "XLF", "XLE"]
    return ["VTI", "VOO", "QQQ", "SCHD", "XLV", "XLF", "MSFT", "LLY"]


def _watchlist_cache_key(mode: str, base_tickers: List[str]) -> str:
    normalized = ",".join(_focus_list(base_tickers, limit=8, default=watchlist_discovery_seed(mode)))
    return f"{mode}:{normalized}"

def _perplexity_watchlist(mode: str, base_tickers: List[str], request_id: str | None = None) -> Optional[str]:
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    focus = ", ".join(_focus_list(base_tickers, limit=8, default=watchlist_discovery_seed(mode)))
    if mode == "swing":
        count = DESK_CONFIGS["swing"]["ticker_count"]
        ask = (
            f"Return {count} comma-separated tickers for multi-day swing trades using verified price/volume data from today. "
            "Favor liquid names with strong relative strength, at least one sector ETF, and avoid duplicating the base list exactly."
        )
    else:
        count = DESK_CONFIGS["long"]["ticker_count"]
        ask = (
            f"Return {count} comma-separated tickers for long-term core holdings. "
            "Blend broad-market ETFs plus 1-2 mega-cap growth/healthcare names. "
            "Replace weaker names with higher quality or defensive plays."
        )
    messages = [
        {
            "role": "system",
            "content": (
                "You are a live market scout, using up-to-the-minute data to refresh watchlists."
                " Keep the list realistic and grounded in today's flows."
                " Treat any base list as user preference context, not a hard constraint."
                " Keep strong names if they still deserve to be there, but replace weak or stale names aggressively when better current opportunities exist."
                " Returning the same list is only correct if it is still truly the best risk-adjusted set."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Base list: {focus}. "
                f"{ask} "
                "Use the base list as a starting bias only, not as a prison. "
                "Optimize for what gives the user the best current opportunity set, not for preserving familiarity. "
                "Only output tickers separated by commas."
            ),
        },
    ]
    raw = _perplexity_chat(messages, model=model, temperature=0.2, source=f"wealth_watchlist_{mode}", request_id=request_id)
    _ai_log_snippet(f"perplexity raw response source=wealth_watchlist_{mode} req_id={request_id}", raw)
    if "," not in raw and " " in raw:
        raw = raw.replace(" ", ",")
    return ",".join([token.strip().upper() for token in raw.split(",") if token.strip()])

def _perplexity_watchlist_with_rationale(mode: str, base_tickers: List[str], request_id: str | None = None) -> Optional[str]:
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    focus = ", ".join(_focus_list(base_tickers, limit=8, default=watchlist_discovery_seed(mode)))
    if mode == "swing":
        count = DESK_CONFIGS["swing"]["ticker_count"]
        ask = (
            f"Return {count} tickers for multi-day swing trades. "
            "Favor liquid names with strong relative strength, at least one sector ETF, and avoid duplicating the base list exactly."
        )
        reason_guidance = (
            "Each reason MUST include a specific number (price target, % move, key level, or dollar figure). "
            "Be concise but concrete."
        )
        example = '[{"ticker":"NVDA","reason":"Holding $920 support with 12% upside to $1,030 resistance; strong volume on pullback."}]'
    else:
        count = DESK_CONFIGS["long"]["ticker_count"]
        ask = (
            f"Return {count} tickers for long-term core holdings. "
            "Blend broad-market ETFs plus 1-2 mega-cap growth/healthcare names. "
            "Replace weaker names with higher quality or defensive plays."
        )
        reason_guidance = (
            "Each reason MUST include a specific number (historical return %, yield %, growth rate, or price level). "
            "Make it compelling for a long-term investor."
        )
        example = '[{"ticker":"VOO","reason":"Tracks the S&P 500 with a 0.03% expense ratio; ~10% annualized returns over the past decade."}]'
    messages = [
        {
            "role": "system",
            "content": (
                "You are a live market scout, using up-to-the-minute data to refresh watchlists."
                " Keep the list realistic and grounded in today's flows."
                " Every reason must cite at least one real number (price, %, yield, level)."
                " Treat any base list as user preference context, not a hard constraint."
                " Keep strong names if they still deserve to be there, but replace weak or stale names aggressively when better current opportunities exist."
                " Returning the same list is only correct if it is still truly the best risk-adjusted set."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Base list: {focus}. {ask} {reason_guidance} "
                "Use the base list as a starting bias only, not as a prison. "
                "Optimize for what gives the user the best current opportunity set, not for preserving familiarity. "
                f"Return JSON only as an array of objects: {example}."
            ),
        },
    ]
    _raw_rationale = _perplexity_chat(
        messages,
        model=model,
        temperature=0.2,
        source=f"wealth_watchlist_{mode}_rationale",
        request_id=request_id,
    )
    _ai_log_snippet(f"perplexity raw response source=wealth_watchlist_{mode}_rationale req_id={request_id}", _raw_rationale)
    return _raw_rationale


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
    # trading action words (never real tickers)
    "BUY", "SELL", "HOLD", "LONG", "PUT", "CALL",
    "TRADE", "SHORT", "SWING", "ENTRY", "EXIT", "STOP",
    "PRICE", "PRICES",
    # time references Perplexity leaks
    "AM", "PM", "ET", "EST", "EDT", "NOW", "TODAY", "WEEK",
    # other Perplexity noise (OPEN=Opendoor, LOW=Lowes are real tickers — excluded)
    "LIVE", "DATA", "NOTE", "ALERT", "NEWS", "TOP",
    "HIGH", "CLOSE",
    # placeholders Perplexity sometimes emits
    "TBD", "TBA",
    # company names Perplexity uses instead of real ticker symbols
    "ALCOA", "CIENA",
}


def _sanitize_ticker(value: str) -> str:
    symbol = re.sub(r"[^A-Z\.]", "", str(value).upper())
    if not symbol or not (1 <= len(symbol) <= 5):
        return ""
    if symbol in _TICKER_STOPWORDS:
        return ""
    return symbol


def _parse_watchlist_rationale(raw: str, size: int) -> Tuple[List[str], List[dict]]:
    if not raw:
        return [], []
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
    except Exception:
        return [], []
    items = []
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            items = data["items"]
        elif isinstance(data.get("suggestions"), list):
            items = data["suggestions"]
        elif isinstance(data.get("tickers"), list):
            items = data["tickers"]
        else:
            items = list(data.values())
    elif isinstance(data, list):
        items = data
    tickers = []
    rationale = []
    for item in items:
        ticker = ""
        reason = ""
        if isinstance(item, str):
            ticker = item
        elif isinstance(item, dict):
            ticker = item.get("ticker") or item.get("symbol") or item.get("name") or ""
            reason = item.get("reason") or item.get("rationale") or item.get("why") or item.get("note") or item.get("thesis") or ""
            if not ticker and len(item) == 1:
                key, value = next(iter(item.items()))
                ticker = key
                reason = str(value)
        symbol = _sanitize_ticker(ticker)
        if not symbol:
            continue
        tickers.append(symbol)
        rationale.append(
            {
                "ticker": symbol,
                "reason": _strip_citations(reason) or "Strong liquidity and quality fit for this strategy.",
            }
        )
        if len(tickers) >= size:
            break
    return tickers, rationale


def _parse_ticker_list(raw: str, size: int) -> list[str]:
    if not raw:
        return []
    cleaned = str(raw).strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
    except Exception:
        data = None
    items = []
    if isinstance(data, dict):
        if isinstance(data.get("tickers"), list):
            items = data["tickers"]
        elif isinstance(data.get("items"), list):
            items = data["items"]
        elif isinstance(data.get("suggestions"), list):
            items = data["suggestions"]
        elif isinstance(data.get("holdings_updates"), list):
            items = data["holdings_updates"]
        else:
            items = list(data.values())
    elif isinstance(data, list):
        items = data
    tickers = []
    if items:
        for item in items:
            symbol = ""
            if isinstance(item, str):
                symbol = item
            elif isinstance(item, dict):
                symbol = item.get("ticker") or item.get("symbol") or item.get("name") or ""
                if not symbol and len(item) == 1:
                    key, _ = next(iter(item.items()))
                    symbol = key
            symbol = _sanitize_ticker(symbol)
            if symbol:
                tickers.append(symbol)
            if len(tickers) >= size:
                break
    else:
        text = cleaned.replace("\n", " ").replace(";", ",")
        items = re.split(r"[,\s]+", text)
        for item in items:
            if not item or len(item) < 2:
                continue
            symbol = _sanitize_ticker(item)
            if symbol:
                tickers.append(symbol)
    deduped = []
    for ticker in tickers:
        if ticker and ticker not in deduped:
            deduped.append(ticker)
        if len(deduped) >= size:
            break
    return deduped


def generate_watchlist_suggestion(
    mode: str,
    base_tickers: List[str],
    with_rationale: bool = False,
    force: bool = False,
    preserve_cached_on_failure: bool = False,
):
    """Ask AI for a compact, theme-specific watchlist."""
    mode = mode.lower()
    req_id = _new_request_id("watchlist")
    key = _watchlist_cache_key(mode, base_tickers)
    cache_ttl = _watchlist_cache_ttl(mode)
    if with_rationale:
        key = f"{key}:rationale"
    now = time.time()
    cached = _WATCHLIST_CACHE.get(key)
    previous_cached = cached if force and preserve_cached_on_failure and cached else None
    if cache_ttl > 0 and not force and cached and (now - cached[0]) < cache_ttl:
        if _ai_logging_enabled():
            _ai_log_info("watchlist cache hit mode=%s req_id=%s", mode, req_id)
        return cached[1]
    started = time.monotonic()
    if with_rationale:
        config = DESK_CONFIGS["swing" if mode == "swing" else "long"]
        count = config["ticker_count"]
        raw = _perplexity_watchlist_with_rationale(mode, base_tickers, request_id=req_id)
        tickers, rationale = _parse_watchlist_rationale(raw or "", count)
        if _ai_logging_enabled():
            _ai_log_info(
                "watchlist rationale parsed mode=%s tickers=%s chars=%s",
                mode,
                len(tickers),
                len(raw or ""),
            )
            if raw and tickers:
                _ai_log_info("watchlist source=Sonar mode=%s rationale=true req_id=%s", mode, req_id)
        if raw and not tickers:
            logger.warning("watchlist parse filtered_all source=wealth_watchlist_%s_rationale", mode)
        if not tickers:
            suggestion = _perplexity_watchlist(mode, base_tickers, request_id=req_id) or ""
            if not suggestion:
                logger.warning("sonar fallback source=wealth_watchlist_%s_rationale reason=no_sonar_response", mode)
                suggestion = generate_watchlist_suggestion(mode, base_tickers, with_rationale=False, force=force) or ""
            tickers = _parse_ticker_list(suggestion or "", count)
            if suggestion and not tickers:
                logger.warning("watchlist parse filtered_all source=wealth_watchlist_%s_fallback", mode)
            _fallback_reason = (
                "High relative strength with favorable risk-reward setup."
                if mode == "swing"
                else "Quality name with strong long-term track record."
            )
            rationale = [
                {"ticker": ticker, "reason": _fallback_reason}
                for ticker in tickers[:count]
            ]
            raw = suggestion
            if _ai_logging_enabled() and tickers:
                _ai_log_info("watchlist source=Sonar mode=%s rationale=fallback req_id=%s", mode, req_id)
        payload = {"tickers": tickers[:count], "rationale": rationale[:count], "raw": raw}
        if force and preserve_cached_on_failure and previous_cached and not payload["tickers"]:
            return previous_cached[1]
        if cache_ttl > 0:
            _WATCHLIST_CACHE[key] = (now, payload)
        if _ai_logging_enabled():
            duration_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info("watchlist duration_ms=%s mode=%s req_id=%s", duration_ms, mode, req_id)
        return payload
    suggestion = _perplexity_watchlist(mode, base_tickers, request_id=req_id)
    if not suggestion:
        logger.warning("sonar fallback source=wealth_watchlist_%s reason=no_sonar_response", mode)
        used_openai = True
        focus = ", ".join(t.upper() for t in base_tickers[:8])
        system = (
            "You are a portfolio assistant generating a concise list of liquid US equities/ETFs. "
            "Keep it tight, diversified, and realistic for the described time horizon. "
            "Favor names with current momentum/liquidity; drop weaker names if better risk-adjusted options exist."
            " Treat the base list as user preference context, not a hard constraint."
            " Keep strong names if they still earn a place, but replace weak or stale names aggressively when better current opportunities exist."
        )
        if mode == "swing":
            config = DESK_CONFIGS["swing"]
            count = config["ticker_count"]
            user = (
                f"Return {count} tickers (comma separated, no prose) for multi-day swing trades. "
                f"Start from the base list but only keep high-conviction names; replace weaker names with stronger momentum/liquidity. "
                f"Include at least one sector ETF or mega-cap. Avoid returning the exact base list unless every name is truly best-in-class. "
                "Optimize for the best current opportunity set, not for preserving familiarity. "
                f"Base list: {focus}."
            )
        else:
            config = DESK_CONFIGS["long"]
            count = config["ticker_count"]
            user = (
                f"Return {count} tickers (comma separated, no prose) for long-term core holds. "
                f"Blend broad-market ETFs plus 1-2 mega-cap growth/healthcare names. Keep only highest conviction from the base; replace weaker names with higher quality or defensive tilt. "
                f"Avoid returning the exact base list unless it is already optimal. Base list: {focus}."
                " Optimize for the best current opportunity set, not for preserving familiarity."
            )
        suggestion = complete(
            system,
            user,
            temperature=config["temperature"],
            max_tokens=min(300, config["max_tokens"] // 2),  # Watchlist is simpler, use less tokens
            frequency_penalty=config["frequency_penalty"],
            source=f"wealth_watchlist_{mode}_openai_fallback",
        )
    else:
        used_openai = False
    if cache_ttl > 0:
        _WATCHLIST_CACHE[key] = (now, suggestion)
    if _ai_logging_enabled():
        config = DESK_CONFIGS["swing" if mode == "swing" else "long"]
        count = config["ticker_count"]
        parsed = _parse_ticker_list(suggestion or "", count)
        _ai_log_info(
            "watchlist parsed mode=%s tickers=%s chars=%s",
            mode,
            len(parsed),
            len(suggestion or ""),
        )
        _ai_log_info(
            "watchlist source=%s mode=%s req_id=%s",
            "OpenAI" if used_openai else "Sonar",
            mode,
            req_id,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        _ai_log_info("watchlist duration_ms=%s mode=%s req_id=%s", duration_ms, mode, req_id)
    if force and preserve_cached_on_failure and previous_cached:
        config = DESK_CONFIGS["swing" if mode == "swing" else "long"]
        count = config["ticker_count"]
        parsed = _parse_ticker_list(suggestion or "", count)
        if not parsed:
            return previous_cached[1]
    return suggestion

def generate_workout(goal: str, level: str, minutes: int = 30) -> dict:
    """Generate a cached daily workout."""
    cache_key = workout_cache_key(level, minutes)

    def _generate():
        return _generate_workout_inner(goal, level, minutes), True

    return _cached_brief(cache_key, _generate)


def _generate_workout_inner(goal: str, level: str, minutes: int = 30) -> dict:
    fitness_level = (level or "mid").strip().lower()
    level_map = {"low": "LOW", "beginner": "LOW", "mid": "MID", "intermediate": "MID", "high": "HIGH", "advanced": "HIGH"}
    level_label = level_map.get(fitness_level, "MID")
    duration = max(int(minutes or 30), 5)
    time_label = "30+ min" if duration >= 30 else "15 min" if duration >= 15 else "5 min"
    system = (
        "You create daily workouts that feel like a quick win -- not a chore.\n\n"
        "The goal: the user reads this and thinks 'I can start this right now' -- not 'I will do this later.'\n\n"
        "Audience:\n"
        "- Ambitious people who are busy and value their time\n"
        "- They want to stay consistent, not train like athletes\n"
        "- They respect simplicity and hate fluff\n\n"
        "Fitness level interpretation (IMPORTANT):\n"
        "- LOW: chair-based or supported movements preferred. No floor work, jumping, or fast transitions.\n"
        "- MID: basic bodyweight movements. Moderate pace.\n"
        "- HIGH: experienced users. Higher intensity and volume allowed.\n\n"
        "Core rules:\n"
        "- Workout MUST fit the user's available time exactly.\n"
        "- No equipment for 5 min and 15 min (home/desk environment).\n"
        "- Equipment allowed for 30+ min but not required.\n"
        "- Safety and accessibility always come first.\n\n"
        "Writing style — CRITICAL:\n"
        "- Short sentences. Direct. No filler.\n"
        "- Instructions should feel like a coach talking, not a manual\n"
        "- Make the workout feel EASIER than it is — remove mental friction\n"
        "- Use formats like '45 seconds each. 15 seconds rest. Just keep going.'\n"
        "- Kill soft language: no 'gently', 'slowly', 'comfortably' unless safety requires it\n"
        "- No emojis. No bootcamp hype. No shaming.\n\n"
        "Engagement rules — CRITICAL:\n"
        "- Add ONE micro-insight early in the main section that makes the user feel smarter\n"
        "  Example: 'Short bursts like this keep burning energy even after you stop.'\n"
        "  Example: 'This targets the muscles that sitting all day makes tight.'\n"
        "- The subtitle should create immediacy — 'Easy to start. Hard to skip.'\n"
        "- Add a low-friction start cue at the beginning of the main section:\n"
        "  Example: 'Start with just 1 round. Momentum takes care of the rest.'\n"
        "  This reduces the mental barrier to starting.\n"
        "- The notes field should reinforce identity: 'This is how people stay consistent — even on busy days.'\n"
        "- Use reward language: 'this is where X shifts' not 'this helps X'\n\n"
        "Structure:\n"
        "- Warmup: brief, no-fuss, gets blood moving\n"
        "- Main: open with low-friction cue, then clear movements, simple rep/time scheme\n"
        "- Cooldown: quick, purposeful\n\n"
        "No medical claims. No advanced jargon. No unnecessary volume."
    )
    user = (
        "Create Today's Workout.\n\n"
        "Inputs:\n"
        f"- fitness_level: {level_label}\n"
        f"- time_to_train: {time_label}\n\n"
        "Requirements:\n"
        "1) Match the workout strictly to the available time.\n"
        "2) Scale intensity based on fitness level.\n"
        "3) No equipment for 5 min and 15 min workouts.\n"
        "4) Include warmup, main workout, and cooldown.\n"
        "5) Keep instructions short and scannable — use line breaks between movements.\n"
        "6) Add ONE micro-insight that makes the workout feel intentional, not random.\n"
        "7) The subtitle should make the user want to start immediately.\n"
        "8) The notes should reinforce identity or consistency.\n\n"
        "Output valid JSON ONLY in this format:\n\n"
        "{\n"
        '  "title": "Today\'s Workout",\n'
        '  "subtitle": "Short line that creates immediacy",\n'
        '  "total_time": "",\n'
        '  "sections": [\n'
        "    {\n"
        '      "name": "Warmup",\n'
        '      "duration": "",\n'
        '      "instructions": ""\n'
        "    },\n"
        "    {\n"
        '      "name": "Main",\n'
        '      "duration": "",\n'
        '      "instructions": ""\n'
        "    },\n"
        "    {\n"
        '      "name": "Cooldown",\n'
        '      "duration": "",\n'
        '      "instructions": ""\n'
        "    }\n"
        "  ],\n"
        '  "notes": "Identity reinforcement or consistency reminder"\n'
        "}"
    )
    raw = health_complete(system, user, source="health_workout")
    parsed = _extract_structured_json_block(_clean_json_text(raw))
    if isinstance(parsed, dict):
        return parsed
    return {
        "title": "Today's Workout",
        "subtitle": "Easy to start. Hard to skip.",
        "total_time": time_label,
        "sections": [
            {"name": "Warmup", "duration": "2 min", "instructions": "Shoulder rolls for 30 seconds. March in place for 90 seconds. Get the blood moving."},
            {"name": "Main", "duration": time_label, "instructions": "45 seconds each. 15 seconds rest. Repeat twice.\n1. Sit-to-stands\n2. Wall push-ups\n3. Standing side leg lifts\nSimple moves. Just keep going."},
            {"name": "Cooldown", "duration": "1 min", "instructions": "Five deep breaths. Roll your neck side to side. Done."},
        ],
        "notes": "This is how people stay consistent — even on busy days.",
    }

_MEAL_REFINEMENT_CHIPS = [
    "restaurant portion",
    "homemade",
    "creamy",
    "oily",
    "fried",
    "extra rice",
]


def _default_meal_refinement_prompt(ambiguity: str) -> str:
    if ambiguity == "high":
        return (
            "Looks solid. If you want, add a quick note like 'restaurant portion' "
            "or 'creamy curry' for a sharper estimate."
        )
    return (
        "Optional: add a quick note like 'restaurant portion' or 'extra rice' "
        "for a sharper estimate."
    )


def _meal_value_text(value) -> str:
    if value is None:
        return "?"
    if isinstance(value, (int, float)):
        if float(value).is_integer():
            return str(int(value))
        return f"{float(value):.1f}".rstrip("0").rstrip(".")
    text = str(value).strip()
    return text or "?"


def _meal_markdown_from_payload(payload: dict) -> str:
    lines: list[str] = []
    score = payload.get("score")
    score_reason = (payload.get("score_reason") or "").strip()
    encouragement = (payload.get("encouragement") or "").strip()
    meal_detected = (payload.get("meal_detected") or "").strip().lower()
    note = (payload.get("note") or "").strip()
    items = payload.get("items") or []
    if meal_detected == "no":
        return note or "That does not look like a food photo. Add a quick text description if you still want Pal to estimate it."
    if score:
        score_label = str(score).strip()
        if score_reason:
            lines.append(f"Pal Nutrition Score: {score_label} - {score_reason}")
        else:
            lines.append(f"Pal Nutrition Score: {score_label}")
    if encouragement:
        lines.append(encouragement)
    normalized_rows: list[dict] = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            name = (item.get("item") or item.get("name") or "").strip()
            if not name:
                continue
            normalized_rows.append(
                {
                    "item": name,
                    "calories": item.get("calories"),
                    "protein": item.get("protein"),
                    "carbs": item.get("carbs"),
                    "fat": item.get("fat"),
                }
            )
    if normalized_rows:
        lines.extend(
            [
                "| Item | Calories | Protein | Carbs | Fat |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        total_calories = total_protein = total_carbs = total_fat = 0.0
        has_numeric = False
        for row in normalized_rows:
            cal = _coerce_float(row.get("calories"))
            protein = _coerce_float(row.get("protein"))
            carbs = _coerce_float(row.get("carbs"))
            fat = _coerce_float(row.get("fat"))
            if any(value is not None for value in (cal, protein, carbs, fat)):
                has_numeric = True
            total_calories += cal or 0.0
            total_protein += protein or 0.0
            total_carbs += carbs or 0.0
            total_fat += fat or 0.0
            lines.append(
                f"| {row['item']} | {_meal_value_text(row.get('calories'))} | {_meal_value_text(row.get('protein'))} g | {_meal_value_text(row.get('carbs'))} g | {_meal_value_text(row.get('fat'))} g |"
            )
        if has_numeric:
            lines.append(
                f"| Total | {_meal_value_text(total_calories)} | {_meal_value_text(total_protein)} g | {_meal_value_text(total_carbs)} g | {_meal_value_text(total_fat)} g |"
            )
    if note:
        note_text = note if note.lower().startswith("note:") else f"Note: {note}"
        lines.append(note_text)
    return "\n\n".join(line for line in lines if line).strip()


def _normalize_meal_analysis_payload(
    payload,
    *,
    member_name: str,
    note_text: str,
    allow_refinement: bool,
) -> dict:
    if not isinstance(payload, dict):
        payload = {}
    meal_detected = (payload.get("meal_detected") or "unclear").strip().lower()
    if meal_detected not in {"yes", "unclear", "no"}:
        meal_detected = "unclear"
    ambiguity = (payload.get("ambiguity_level") or "medium").strip().lower()
    if ambiguity not in {"low", "medium", "high"}:
        ambiguity = "medium"
    chips = payload.get("refinement_chips")
    if not isinstance(chips, list):
        chips = []
    chips = [str(chip).strip().lower() for chip in chips if str(chip).strip()]
    if not chips:
        chips = list(_MEAL_REFINEMENT_CHIPS)
    if len(chips) > 6:
        chips = chips[:6]
    offer_refinement = bool(payload.get("offer_refinement"))
    refinement_prompt = (payload.get("refinement_prompt") or "").strip()
    if meal_detected == "no":
        offer_refinement = False
        refinement_prompt = ""
        chips = []
    elif note_text:
        offer_refinement = False
        refinement_prompt = ""
        chips = []
    elif not allow_refinement:
        offer_refinement = False
        refinement_prompt = ""
        chips = []
    elif ambiguity in {"medium", "high"}:
        offer_refinement = True
        if not refinement_prompt:
            refinement_prompt = _default_meal_refinement_prompt(ambiguity)
    else:
        offer_refinement = False
        refinement_prompt = ""
        chips = []
    normalized = {
        "meal_detected": meal_detected,
        "ambiguity_level": ambiguity,
        "score": payload.get("score"),
        "score_reason": payload.get("score_reason"),
        "encouragement": payload.get("encouragement"),
        "items": payload.get("items") if isinstance(payload.get("items"), list) else [],
        "note": payload.get("note"),
        "offer_refinement": offer_refinement,
        "refinement_prompt": refinement_prompt,
        "refinement_chips": chips,
    }
    normalized["analysis"] = _meal_markdown_from_payload(normalized)
    if not normalized["analysis"]:
        fallback_name = member_name or "friend"
        normalized["analysis"] = (
            f"Pal Nutrition Score: 6.5/10 - Balanced enough to log, but some details are unclear.\n\n"
            f"Nice catch, {fallback_name}. A quick note can sharpen the estimate.\n\n"
            "Note: Pal estimated the meal conservatively."
        )
    return normalized


def _extract_not_meal_message(raw: str) -> Optional[str]:
    text = (raw or "").strip()
    if not text:
        return None
    direct_match = re.search(r"(?:^|\n)\s*NOT_MEAL:\s*([^\n]+)", text, re.IGNORECASE)
    if direct_match:
        return direct_match.group(1).strip()
    return None


def analyze_meal(
    description: str,
    photo: Optional[bytes] = None,
    photo_mime: Optional[str] = None,
    member_name: Optional[str] = None,
    goal: Optional[str] = None,
    goal_label: Optional[str] = None,
    allow_refinement: bool = True,
) -> dict:
    system = (
        "You are Pal, an encouraging nutrition coach. Estimate meal macros and calories from a meal photo "
        "and optional notes. Return valid JSON only."
    )
    note_text = (description or "").strip()
    name = (member_name or "friend").strip() or "friend"
    normalized_goal = (goal or "recomp").strip().lower() or "recomp"
    goal_name = (goal_label or "").strip() or {
        "cut": "Lose Fat",
        "bulk": "Build Muscle",
        "recomp": "Lean & Strong",
    }.get(normalized_goal, "Lean & Strong")
    schema = (
        '{"meal_detected":"yes|no|unclear","ambiguity_level":"low|medium|high",'
        '"score":"7/10","score_reason":"<=14 words","encouragement":"<=14 words",'
        '"items":[{"item":"string","calories":0,"protein":0,"carbs":0,"fat":0}],'
        '"note":"short plain sentence","offer_refinement":false,"refinement_prompt":"","refinement_chips":[]}'
    )
    user_text = (
        "Estimate the meal as eaten using the photo"
        + (f" and these notes: {note_text}." if note_text else ".")
        + f" The member's name is {name}. Their current fitness goal is {goal_name}.\n"
        + f"Return JSON exactly matching {schema}.\n"
        + "Treat clearly visible single foods and simple snacks as valid food photos. "
        + "A banana, apple, orange, protein bar, coffee drink, smoothie, yogurt cup, or a single plated item should still be analyzed.\n"
        + "Use meal_detected='no' only if the image does not clearly show any food, meal, snack, or drink at all.\n"
        + "If meal_detected='no', set items to an empty array, leave score/score_reason/encouragement blank, "
        + "and set note to a short plain sentence like 'This looks like a floor tile, not a food photo. Upload a food photo or add a quick text description.'\n"
        + "If meal_detected='yes' or 'unclear', provide a score from 1-10 in score as '7/10', a concise score_reason, "
        + f"one upbeat encouragement sentence addressed to {name} tied naturally to {goal_name}, "
        + "an items array with one row per visible food or drink, and one short practical note aligned with the goal.\n"
        + "For simple single foods like an apple or banana, still provide one item row and a full estimate.\n"
        + "Do not include markdown, prose outside JSON, or extra keys."
    )

    if not photo:
        text = health_complete(system, user_text, source="health_meal_text")
        parsed = _extract_meal_analysis_payload(text)
        if isinstance(parsed, dict):
            return _normalize_meal_analysis_payload(
                parsed,
                member_name=name,
                note_text=note_text,
                allow_refinement=False,
            )
        return {
            "analysis": text,
            "meal_detected": "yes",
            "ambiguity_level": "low",
            "offer_refinement": False,
            "refinement_prompt": "",
            "refinement_chips": [],
        }

    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    started = time.monotonic()
    photo, photo_mime = _prepare_meal_analysis_image(photo, photo_mime)
    image_b64 = base64.b64encode(photo).decode("utf-8")
    mime = photo_mime or "image/jpeg"
    content = [
        {"type": "text", "text": user_text},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]

    if _ai_logging_enabled():
        _ai_log_info(
            "meal photo analysis start model=%s photo_bytes=%s note_present=%s",
            model,
            len(photo),
            bool(note_text),
        )

    try:
        raw = _chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            model=model,
            source="health_meal_photo",
        )
        if _ai_logging_enabled():
            _ai_log_info(
                "meal photo analysis success model=%s duration_ms=%s",
                model,
                int((time.monotonic() - started) * 1000),
            )
        parsed = _extract_meal_analysis_payload(raw)
        if isinstance(parsed, dict):
            return _normalize_meal_analysis_payload(
                parsed,
                member_name=name,
                note_text=note_text,
                allow_refinement=False,
            )
        not_meal_message = _extract_not_meal_message(raw)
        if not_meal_message:
            return {
                "analysis": not_meal_message,
                "meal_detected": "no",
                "ambiguity_level": "low",
                "offer_refinement": False,
                "refinement_prompt": "",
                "refinement_chips": [],
            }
        return {
            "analysis": raw,
            "meal_detected": "unclear",
            "ambiguity_level": "medium",
            "offer_refinement": False,
            "refinement_prompt": "",
            "refinement_chips": [],
        }
    except Exception as e:
        logger.warning("Meal photo analysis failed model=%s error=%s", model, e)
        return {
            "analysis": (
                "Pal Nutrition Score: 6.0/10 - A quick estimate is still possible, but the photo needs a clearer read.\n\n"
                f"Nice catch, {name}. Add a short note and Pal can better map it to your {goal_name} goal.\n\n"
                "Easy upgrade: Try a quick description like 'large bowl of white rice' for a cleaner breakdown."
            ),
            "meal_detected": "unclear",
            "ambiguity_level": "medium",
            "offer_refinement": False,
            "refinement_prompt": "",
            "refinement_chips": [],
        }

def analyze_macro_photo(goal: str, weight_lbs: float, photo: Optional[bytes], photo_mime: Optional[str] = None) -> Optional[str]:
    if not photo:
        return None
    system = "You are a certified nutrition coach specializing in macro planning."
    user_text = (
        "Assess the athlete's physique from the photo to inform macro targets. "
        f"Goal: {goal}. Current weight: {weight_lbs:.1f} lbs. "
        "Give 2-3 short bullet cues covering body fat trends, muscle tone, and priority adjustments."
    )
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    image_b64 = base64.b64encode(photo).decode("utf-8")
    mime = photo_mime or "image/jpeg"
    content = [
        {"type": "text", "text": user_text},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]
    try:
        return _chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            model=model,
        )
    except Exception as e:
        print(f"[macro-photo-error] goal={goal} weight={weight_lbs} error={e}")
        return None

def _clean_json_text(raw: str) -> str:
    if not raw:
        return ""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    text = text.replace(""", '"').replace(""", '"').replace("'", "'").replace("'", "'")
    return text


def _extract_structured_json_block(text: str):
    if not text:
        return None
    decoder = json.JSONDecoder()
    first_idx = None
    for idx, char in enumerate(text):
        if char in "{[":
            first_idx = idx
            break
    if first_idx is not None:
        try:
            data, _ = decoder.raw_decode(text[first_idx:])
            return data
        except ValueError:
            pass
    for idx, char in enumerate(text):
        if char in "{[":
            snippet = text[idx:]
            try:
                data, _ = decoder.raw_decode(snippet)
                return data
            except ValueError:
                continue
    for idx, char in enumerate(text):
        if char in "{[":
            snippet = text[idx:]
            try:
                return ast.literal_eval(snippet)
            except Exception:
                continue
    return None


def _repair_meal_analysis_json_text(raw: str) -> str:
    text = _clean_json_text(raw or "")
    if not text:
        return ""
    # Handle accidental apostrophe fragments like `, ' "score_reason"` that break decoding.
    text = re.sub(r",\s*',\s*\"", ', "', text, flags=re.MULTILINE)
    # Handle malformed item rows such as `[f "item": ...`.
    text = re.sub(
        r"([\\[,])\s*f\s+(?=\"item\"\\s*:)",
        r'\1{"item":',
        text,
        flags=re.IGNORECASE,
    )
    # Handle key-name artifacts after delimiters, e.g. `, ' "key": ...`.
    text = re.sub(
        r"([,{]\s*)'(?=\s*\"[A-Za-z_][A-Za-z0-9_]*\"\s*:)",
        r"\1",
        text,
    )
    return text


def _extract_meal_analysis_payload(raw: str):
    candidates = []
    clean_text = _clean_json_text(raw or "")
    repaired_text = _repair_meal_analysis_json_text(raw or "")
    if clean_text:
        candidates.append(clean_text)
    if repaired_text and repaired_text != clean_text:
        candidates.append(repaired_text)
    for candidate in candidates:
        if not candidate:
            continue
        payload = _extract_structured_json_block(candidate)
        if isinstance(payload, dict):
            return payload
        try:
            payload = json.loads(candidate)
            if isinstance(payload, dict):
                return payload
        except Exception:
            payload = None
        try:
            payload = ast.literal_eval(candidate)
            if isinstance(payload, dict):
                return payload
        except Exception:
            payload = None
    return None


def _extract_json_list_block(text: str):
    if not text:
        return None
    decoder = json.JSONDecoder()
    first_idx = text.find("[")
    if first_idx != -1:
        try:
            data, _ = decoder.raw_decode(text[first_idx:])
            if isinstance(data, list):
                return data
        except ValueError:
            pass
        last_idx = text.rfind("]")
        if last_idx > first_idx:
            snippet = text[first_idx : last_idx + 1]
            try:
                data = json.loads(snippet)
                if isinstance(data, list):
                    return data
            except Exception:
                pass
    for idx, char in enumerate(text):
        if char != "[":
            continue
        try:
            data, _ = decoder.raw_decode(text[idx:])
        except ValueError:
            continue
        if isinstance(data, list):
            return data
    return None


def _extract_json_with_keys(text: str, keys: set[str]):
    if not text:
        return None
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char not in "{[":
            continue
        snippet = text[idx:]
        try:
            data, _ = decoder.raw_decode(snippet)
        except ValueError:
            continue
        if isinstance(data, dict) and any(key in data for key in keys):
            return data
    return None


def _extract_json_around_key(text: str, key: str):
    if not text or not key:
        return None
    target = f'"{key}"'
    idx = text.find(target)
    if idx == -1:
        return None
    start = text.rfind("{", 0, idx)
    if start == -1:
        return None
    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(text[start:])
    except ValueError:
        return None
    if isinstance(data, dict) and key in data:
        return data
    return None


def _pulse_watch_list(blocks, exclude_tickers: set[str] | None = None) -> list[dict[str, str]]:
    """Normalize AI payload for long/short watchlists.

    *exclude_tickers* is an optional set of tickers already used in the
    other list, preventing the same ticker from appearing in both longs
    and shorts.
    """
    if not blocks:
        return []
    normalized: list[dict[str, str]] = []
    seen: set[str] = set(exclude_tickers or ())
    if isinstance(blocks, dict):
        blocks = [blocks]
    if not isinstance(blocks, Iterable):
        return []
    for block in blocks:
        ticker = ""
        reason = ""
        if isinstance(block, dict):
            ticker = (block.get("ticker") or block.get("symbol") or "").strip().upper()
            reason = (block.get("reason") or block.get("note") or block.get("catalyst") or "").strip()
        elif isinstance(block, str):
            text = block.strip().strip('"').strip()
            if ":" in text:
                ticker, reason = text.split(":", 1)
                ticker = ticker.strip().upper()
                reason = reason.strip()
            else:
                ticker = text.strip().upper()
                reason = ""
        if not ticker:
            continue
        # Validate ticker format: 1-5 uppercase letters, optional .XX suffix (e.g. BRK.B)
        sanitized = re.sub(r"[^A-Z\.]", "", ticker)
        if not sanitized or not _OPTIONS_TICKER_PATTERN.match(sanitized):
            logger.warning("pulse_watch_list rejected invalid ticker: %r", ticker)
            continue
        if sanitized in _TICKER_STOPWORDS:
            logger.warning("pulse_watch_list rejected stopword ticker: %r", ticker)
            continue
        ticker = sanitized
        # Deduplicate within this list and across the other list
        if ticker in seen:
            continue
        seen.add(ticker)
        if not reason:
            reason = "Monitoring price action."
        normalized.append({"ticker": ticker, "reason": reason})
        if len(normalized) >= 3:
            break
    return normalized


def _clean_market_pulse_text(value: str) -> str:
    text = _strip_citations(str(value or "").strip())
    text = re.sub(r"\b(sonar|perplexity|openai)\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _normalize_market_regime(value: str) -> str:
    text = _clean_market_pulse_text(value)
    if not text:
        return ""
    lowered = text.lower()
    phrase_map = {
        "risk on": "Risk-on",
        "risk-on": "Risk-on",
        "risk off": "Risk-off",
        "risk-off": "Risk-off",
        "event driven": "Event-driven",
        "event-driven": "Event-driven",
    }
    for source, target in phrase_map.items():
        if source in lowered:
            return target
    match = re.search(r"\b[a-z]+(?:-[a-z]+)?\b", lowered)
    if not match:
        return ""
    token = match.group(0)
    normalized = "-".join(part.capitalize() for part in token.split("-"))
    return normalized if normalized in _MARKET_PULSE_ALLOWED_REGIMES else ""


def _derive_market_regime(summary: str, long_watch: list[dict], short_watch: list[dict]) -> str:
    lowered = (summary or "").lower()
    if not summary or _summary_mentions_closed(summary) or "extended hours" in lowered:
        return ""
    if len(long_watch) >= 1 and len(short_watch) >= 1:
        return "Rotation"
    if any(term in lowered for term in ("oil", "strait", "hormuz", "tariff", "geopolit", "inflation", "yield", "rates")):
        return "Defensive" if short_watch else "Fragile"
    if any(term in lowered for term in ("fed", "cpi", "ppi", "nfp", "jobs", "payroll", "earnings", "guidance")):
        return "Event-driven"
    desk_regime = _desk_market_regime(summary, long_watch, short_watch)
    if desk_regime == "Risk-on":
        return "Risk-on"
    if desk_regime == "Risk-off":
        return "Risk-off"
    if len(long_watch) >= 2:
        return "Broadening"
    if len(short_watch) >= 2:
        return "Fragile"
    if len(long_watch) == 1 or len(short_watch) == 1:
        return "Narrow"
    return ""


def _market_edge_regime_bucket(regime: str, summary: str, long_watch: list[dict], short_watch: list[dict]) -> str:
    normalized = (regime or "").strip().lower()
    if normalized in {"risk-off", "defensive", "fragile"}:
        return "riskoff"
    if normalized in {"event-driven", "rotation", "narrow"}:
        return "chop"
    if normalized in {"risk-on", "broadening"}:
        return "trend"
    lowered = (summary or "").lower()
    if long_watch and short_watch:
        return "chop"
    if len(long_watch) >= 2 and not short_watch and any(term in lowered for term in ("surge", "breakout", "rally", "jump", "stronger")):
        return "breakout"
    if long_watch and not short_watch:
        return "trend"
    if short_watch:
        return "riskoff"
    return "chop"


def _derive_market_edge(summary: str, long_watch: list[dict], short_watch: list[dict], regime: str = "") -> str:
    lowered = (summary or "").lower()
    if not summary or _summary_mentions_closed(summary) or "extended hours" in lowered:
        return ""
    bucket = _market_edge_regime_bucket(regime, summary, long_watch, short_watch)
    if bucket == "breakout":
        return "Breakout pressure is building - watch for follow-through beyond the first leaders."
    if bucket == "trend":
        if any(term in lowered for term in ("oil", "strait", "hormuz", "energy")):
            return "Energy leadership is holding - watch whether strength broadens beyond the current winners."
        if any(term in lowered for term in ("fed", "cpi", "ppi", "inflation", "yield", "rates")):
            return "Trend support is holding - watch whether rate pressure keeps leadership unusually narrow."
        return "Trend support is holding - watch whether leadership broadens beyond the current winners."
    if bucket == "riskoff":
        if any(term in lowered for term in ("oil", "strait", "hormuz", "energy")):
            return "Defensive rotation is building - watch whether energy leadership can offset broader pressure."
        if any(term in lowered for term in ("fed", "cpi", "ppi", "inflation", "yield", "rates")):
            return "Defensive rotation is building - watch whether rate-sensitive weakness spreads beyond obvious laggards."
        return "Defensive rotation is building - watch whether downside pressure spreads beyond the obvious laggards."
    if any(term in lowered for term in ("deadline", "ceasefire", "talks", "truce", "tariff", "headline")):
        return "Headline-driven chop - watch reaction to the next policy headline."
    if any(term in lowered for term in ("oil", "strait", "hormuz", "energy")):
        return "Headline-driven chop - watch whether energy leadership can outlast the next policy swing."
    if any(term in lowered for term in ("fed", "cpi", "ppi", "inflation", "yield", "rates")):
        return "Rates-driven chop persists - watch whether buyers keep stepping in after each headline swing."
    if any(term in lowered for term in ("jobs", "payroll", "labor", "nfp")):
        return "Macro-driven chop persists - watch whether cyclicals firm or defensives retake control."
    if any(term in lowered for term in ("earnings", "guidance")):
        return "Headline-driven chop - watch whether leadership broadens beyond the first winners."
    if long_watch and short_watch:
        return "Headline-driven chop - watch whether weakness spreads or leadership finally broadens."
    if long_watch:
        return "Trend support is holding - watch whether today's winners pull in broader participation."
    if short_watch:
        return "Defensive rotation is building - watch whether pressure spreads beyond the current laggards."
    return ""


def _normalize_market_edge(value: str, summary: str) -> str:
    text = _clean_market_pulse_text(value)
    if not text:
        return ""
    words = [word for word in re.split(r"\s+", text) if word]
    if len(words) < 10 or len(words) > 16:
        return ""
    if len(re.findall(r"[.!?]", text)) > 1:
        return ""
    lowered = text.lower()
    if any(term in lowered for term in ("should ", "consider ", "buy ", "sell ", "add ", "avoid ", "expect ", "likely ", "could ", "may ")):
        return ""
    if "monitor closely" in lowered or "keep an eye on" in lowered:
        return ""
    if "watch " not in lowered and "wait for" not in lowered:
        return ""
    summary_clean = _clean_market_pulse_text(summary).lower()
    if summary_clean and (lowered == summary_clean or lowered in summary_clean or summary_clean in lowered):
        return ""
    return text


def _clean_market_watch_reason(reason: str, *, closed_content_ok: bool) -> str:
    cleaned = _clean_market_pulse_text(reason)
    if not cleaned:
        return ""
    if _CATALYST_TRADE_RE.search(cleaned):
        return ""
    if (_summary_mentions_closed(cleaned) or _summary_mentions_holiday(cleaned)) and not closed_content_ok:
        return ""
    if _CATALYST_VAGUE_CONTAINS_RE.search(cleaned):
        return ""
    if _CATALYST_VAGUE_RE.match(cleaned):
        return ""
    words = cleaned.split()
    if len(words) < 5:
        return ""
    if len(words) > 18:
        cleaned = " ".join(words[:18]).rstrip(".,;:") + "."
    if not _CATALYST_SPECIFIC_RE.search(cleaned):
        return ""
    return cleaned


def _normalize_market_pulse(payload) -> dict:
    """Ensure dashboard pulse payload always has summary + lists."""
    summary = ""
    market_edge = ""
    regime = ""
    as_of_et = ""
    now_et = datetime.now(ET_ZONE)
    is_market_closed = not _is_market_open(now_et)
    if isinstance(payload, str):
        raw = _clean_json_text(payload).strip()
        if raw.startswith("{") or raw.startswith("["):
            try:
                payload = json.loads(raw)
            except Exception:
                payload = raw
        if isinstance(payload, str) and "{" in payload and "}" in payload:
            try:
                snippet = payload[payload.find("{") : payload.rfind("}") + 1]
                payload = json.loads(snippet)
            except Exception:
                payload = payload
    if isinstance(payload, dict):
        as_of_et = str(payload.get("as_of_et") or "").strip()
        summary = str(payload.get("summary") or payload.get("pulse") or "").strip()
        market_edge = str(payload.get("market_edge") or "").strip()
        regime = str(payload.get("regime") or "").strip()
        long_watch = _pulse_watch_list(payload.get("long_watch") or payload.get("topLong"))
        # Pass long tickers as exclusions so no ticker appears in both lists
        long_tickers = {item["ticker"] for item in long_watch}
        short_watch = _pulse_watch_list(
            payload.get("short_watch") or payload.get("topShort"),
            exclude_tickers=long_tickers,
        )
    else:
        summary = str(payload or "").strip()
        long_watch = []
        short_watch = []
    # Determine whether "closed" / "holiday" language is accurate.
    # For the headline, "closed" is valid from 4pm ET onward (regular
    # hours end), on weekends, and on holidays.
    is_holiday_today = _is_market_holiday(now_et.date())
    _headline_hour = now_et.hour
    headline_closed_ok = _headline_hour >= 16 or _headline_hour < 4 or now_et.weekday() >= 5 or is_holiday_today
    # Catalyst reasons still use the stricter 8pm-4am window.
    full_closed = _is_full_closed_window(now_et)
    is_weekend = now_et.weekday() >= 5
    closed_content_ok = full_closed or is_weekend or is_holiday_today
    if summary:
        if summary.startswith("{") or summary.startswith("["):
            parsed_summary = None
            try:
                parsed_summary = json.loads(_clean_json_text(summary))
            except Exception:
                parsed_summary = None
            if isinstance(parsed_summary, dict):
                summary = str(parsed_summary.get("pulse") or parsed_summary.get("summary") or "").strip()
            elif parsed_summary is None:
                summary = ""
        summary = re.sub(r"\[\d+\]", "", summary).strip()
        summary = re.sub(r"\b(sonar|perplexity|openai)\b", "", summary, flags=re.IGNORECASE).strip()
        summary = re.sub(r"\s{2,}", " ", summary).strip()
        # Reject headline if "market(s)...closed" during market hours,
        # or "closed...holiday" on a non-holiday.  Single sentence —
        # no need to split; just blank the whole headline.
        reject_closed = _summary_mentions_closed(summary) and not headline_closed_ok
        reject_holiday = _summary_mentions_holiday(summary) and not is_holiday_today
        if reject_closed or reject_holiday:
            summary = ""
    if not summary and is_market_closed:
        summary = "U.S. markets are currently closed."
    cleaned_long_watch: list[dict[str, str]] = []
    for item in long_watch:
        if not isinstance(item, dict):
            continue
        reason = _clean_market_watch_reason(item.get("reason") or "", closed_content_ok=closed_content_ok)
        if not reason:
            continue
        cleaned_long_watch.append({"ticker": item.get("ticker") or "", "reason": reason})
    long_watch = cleaned_long_watch[:3]

    cleaned_short_watch: list[dict[str, str]] = []
    long_tickers = {item["ticker"] for item in long_watch if item.get("ticker")}
    for item in short_watch:
        if not isinstance(item, dict):
            continue
        ticker = item.get("ticker") or ""
        if not ticker or ticker in long_tickers:
            continue
        reason = _clean_market_watch_reason(item.get("reason") or "", closed_content_ok=closed_content_ok)
        if not reason:
            continue
        cleaned_short_watch.append({"ticker": ticker, "reason": reason})
    short_watch = cleaned_short_watch[:3]

    regime = _normalize_market_regime(regime)
    if not regime:
        regime = _derive_market_regime(summary, long_watch, short_watch)
    market_edge = _normalize_market_edge(market_edge, summary)
    if not market_edge:
        market_edge = _derive_market_edge(summary, long_watch, short_watch, regime)
    return {
        "summary": summary,
        "market_edge": market_edge,
        "regime": regime,
        "long_watch": long_watch,
        "short_watch": short_watch,
        "as_of_et": as_of_et,
    }


def _apply_quiet_market_fallback(note: dict) -> dict:
    if not isinstance(note, dict):
        return note
    if (note.get("summary") or "").strip():
        return note
    note["summary"] = "No dominant market driver right now."
    if not (note.get("market_edge") or "").strip():
        note["market_edge"] = "Conditions are quiet - watch for the first clear directional move."
    return note


def _clear_market_pulse_content(note: dict) -> dict:
    if not isinstance(note, dict):
        return note
    note["summary"] = ""
    note["market_edge"] = ""
    note["regime"] = ""
    note["long_watch"] = []
    note["short_watch"] = []
    return note


def refresh_notable_disclosures(limit: int = 5) -> Optional[dict]:
    if not _sonar_configured_for_wealth():
        _ai_log_info("notable disclosures refresh skipped: sonar not configured")
        return None
    system = (
        "You summarize notable institutional and public disclosure activity for beginner investors. "
        "Be factual, calm, and non-promotional. Avoid prices, predictions, and hype."
    )
    user = (
        "Return JSON only with this shape:\n"
        "{\n"
        '  "items": [\n'
        "    {\n"
        '      "source_type": "INSTITUTIONAL_13F" | "PUBLIC_DISCLOSURE",\n'
        '      "entity": "Entity name",\n'
        '      "theme": "Short theme",\n'
        '      "tickers": ["AAA", "BBB"],\n'
        '      "move": "Short description of the move",\n'
        '      "alpha": "Short performance or context cue",\n'
        '      "reported_period": "Recent filings",\n'
        '      "delay_note": "Delayed disclosure"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        f"Provide up to {limit} items. Use major U.S.-listed names. No prices."
    )
    payload = _perplexity_json_call(system, user, source="foundation_disclosures_refresh")
    if not isinstance(payload, dict):
        return None
    items = payload.get("items")
    if items is None and any(payload.get(key) for key in ("source_type", "entity", "theme", "tickers")):
        items = [payload]
    if items is None:
        return None
    if not isinstance(items, list):
        return None
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            continue
        tickers = item.get("tickers") or []
        if isinstance(tickers, str):
            tickers = [t.strip() for t in tickers.split(",")]
        if not isinstance(tickers, list):
            tickers = []
        tickers = [_sanitize_options_ticker(t) for t in tickers if isinstance(t, str)]
        tickers = [t for t in tickers if t]
        entity = str(item.get("entity") or "").strip()
        if not entity or not tickers:
            continue
        cleaned.append(
            {
                "source_type": str(item.get("source_type") or "").strip() or "INSTITUTIONAL_13F",
                "entity": entity,
                "theme": str(item.get("theme") or "").strip(),
                "tickers": tickers[:3],
                "move": str(item.get("move") or "").strip(),
                "alpha": str(item.get("alpha") or "").strip(),
                "reported_period": str(item.get("reported_period") or "Recent filings").strip(),
                "delay_note": str(item.get("delay_note") or "Delayed disclosure").strip(),
            }
        )
        if len(cleaned) >= limit:
            break
    if not cleaned:
        return None
    return {"enabled": True, "items": cleaned}


def _normalize_foundation_wealth_brief(payload) -> dict:
    if isinstance(payload, dict):
        headline = str(payload.get("headline") or "").strip()
        what_happened = str(payload.get("what_happened") or payload.get("whatHappened") or "").strip()
        why_it_matters = str(payload.get("why_it_matters") or payload.get("whyItMatters") or "").strip()
        today_step = str(payload.get("today_step") or payload.get("todayStep") or "").strip()
        learn = str(payload.get("learn") or payload.get("micro_concept") or "").strip()
    else:
        headline = ""
        what_happened = ""
        why_it_matters = ""
        today_step = ""
        learn = ""
    summary_parts = [part for part in [headline, what_happened, why_it_matters, today_step] if part]
    summary = " ".join(summary_parts).strip()
    return {
        "headline": headline,
        "what_happened": what_happened,
        "why_it_matters": why_it_matters,
        "today_step": today_step,
        "learn": learn,
        "summary": summary,
        "long_watch": [],
        "short_watch": [],
    }


def _normalize_health_trend(trend) -> Optional[dict]:
    if isinstance(trend, dict):
        title = str(trend.get("title") or trend.get("headline") or trend.get("topic") or "").strip()
        insight = str(
            trend.get("insight") or trend.get("note") or trend.get("summary") or trend.get("description") or ""
        ).strip()
        bonus = str(trend.get("bonus") or trend.get("extra") or trend.get("proof") or "").strip()
        color = str(trend.get("color") or trend.get("vibe") or trend.get("detail") or "").strip()
    else:
        title = ""
        insight = ""
        bonus = ""
        color = ""
    if not title and not insight and not bonus and not color:
        return None
    return {"title": title, "insight": insight, "bonus": bonus, "color": color}


def _normalize_health_brief(payload) -> dict:
    def _format_list_text(items: list[str]) -> str:
        cleaned = [str(item).strip() for item in items if str(item).strip()]
        if not cleaned:
            return ""
        if len(cleaned) == 1:
            return cleaned[0]
        sentence = ". ".join(cleaned)
        if not sentence.endswith("."):
            sentence += "."
        return sentence

    if isinstance(payload, str):
        cleaned = _clean_json_text(payload)
        extracted = _extract_structured_json_block(cleaned)
        if extracted is not None:
            payload = extracted
        else:
            payload = cleaned
    if isinstance(payload, list):
        list_payload = [str(item).strip() for item in payload if str(item).strip()]
        if list_payload:
            payload = {"tip": _format_list_text(list_payload)}
        else:
            for block in payload:
                if isinstance(block, dict):
                    payload = block
                    break
    if isinstance(payload, dict):
        # New hook/body schema (Mind & Body Pulse v2)
        hook = str(payload.get("hook") or "").strip()
        body = str(payload.get("body") or "").strip()
        if hook:
            # Map hook → tip, body → extra for template compatibility
            tip = hook
            extra = body
            stat = ""
            routine_items = []
            trend = None
            content_type = _detect_content_type(hook)
        else:
            content_type = ""
            # Legacy schema fallback
            tip = str(
                payload.get("tip")
                or payload.get("summary")
                or payload.get("message")
                or payload.get("trend")
                or ""
            ).strip()
            if tip.startswith("[") and tip.endswith("]"):
                parsed_tip = _extract_structured_json_block(tip)
                if isinstance(parsed_tip, list):
                    tip = _format_list_text(parsed_tip)
            trend = _normalize_health_trend(payload.get("trend") or payload.get("headline"))
            extra = str(payload.get("extra") or payload.get("bonus") or payload.get("action") or "").strip()
            stat = str(payload.get("stat") or payload.get("flex") or payload.get("callout") or "").strip()
            routine_raw = payload.get("routine") or payload.get("micro_routine") or []
            if isinstance(routine_raw, str):
                cleaned = _clean_json_text(routine_raw)
                parsed = _extract_structured_json_block(cleaned)
                if isinstance(parsed, list):
                    routine_items = [str(item).strip() for item in parsed if str(item).strip()]
                else:
                    routine_items = [chunk.strip("-• ").strip() for chunk in routine_raw.split("\n") if chunk.strip()]
            elif isinstance(routine_raw, list):
                routine_items = [str(item).strip() for item in routine_raw if str(item).strip()]
            else:
                routine_items = []
    else:
        tip = str(payload or "").strip()
        trend = None
        extra = ""
        stat = ""
        routine_items = []
        content_type = ""
    return {"tip": tip, "extra": extra, "stat": stat, "routine": routine_items[:3], "trend": trend, "content_type": content_type}

def _focus_list(items: List[str], *, limit: int, default: list[str]) -> list[str]:
    cleaned: list[str] = []
    for symbol in items[:limit]:
        token = (symbol or "").strip().upper()
        if token and token not in cleaned:
            cleaned.append(token)
    return cleaned or default[:limit]

def transformation_preview(
    goal: str,
    level: str,
    weeks: int = 8,
    target_weight: Optional[float] = None,
    gender: Optional[str] = None,
) -> str:
    system = "You are a transformation coach. Speak with encouragement and clarity."
    goal_label = goal.replace("_", " ").strip()
    weight_line = f"Target weight: {target_weight:.0f} lbs." if target_weight else "Target weight: keep it flexible."
    gender_line = f"Gender: {gender}." if gender else "Gender: not specified."
    user = (
        "Write a concise body transformation preview with 5-7 short lines. "
        "Each line starts with a lightweight emoji. "
        f"Context: goal={goal_label}, timeline={weeks} weeks. {weight_line} {gender_line} "
        "Mention physique cues, energy, and a simple consistency cue. Keep it punchy."
    )
    return health_complete(system, user, temperature=0.5, source="health_preview")

_BRIEF_CACHE: dict[str, tuple[float, Any]] = {}
_BRIEF_INFLIGHT: dict[str, threading.Event] = {}
_BRIEF_INFLIGHT_LOCK = threading.Lock()
_BRIEF_FILE_CACHE_NAME = "brief_cache.json"
_DESK_FILE_CACHE_NAME = "desk_cache.json"

def _brief_cache_dir() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "logs"))

def _brief_cache_file_path() -> str:
    return os.path.join(_brief_cache_dir(), _BRIEF_FILE_CACHE_NAME)

def _desk_cache_file_path() -> str:
    return os.path.join(_brief_cache_dir(), _DESK_FILE_CACHE_NAME)

def _read_brief_file_cache() -> dict:
    path = _brief_cache_file_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _write_brief_file_cache(data: dict) -> None:
    try:
        os.makedirs(_brief_cache_dir(), exist_ok=True)
        path = _brief_cache_file_path()
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp_path, path)
    except Exception:
        return

def _read_desk_file_cache() -> dict:
    path = _desk_cache_file_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _write_desk_file_cache(data: dict) -> None:
    try:
        os.makedirs(_brief_cache_dir(), exist_ok=True)
        path = _desk_cache_file_path()
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp_path, path)
    except Exception:
        return


# ---------------------------------------------------------------------------
# Hook history for Mind & Body Pulse deduplication + content-type rotation
# ---------------------------------------------------------------------------
_HOOK_HISTORY_FILE = "health_hook_history.json"
_HOOK_HISTORY_MAX = 10  # keep last 10 hooks for dedup
_CONTENT_TYPES = ["celebrity", "shortcut", "psychology", "relatable"]


def _hook_history_path() -> str:
    return os.path.join(_brief_cache_dir(), _HOOK_HISTORY_FILE)


def _read_hook_history() -> list[dict]:
    """Return list of recent hook entries: [{hook, body, content_type, ts}, ...]"""
    path = _hook_history_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_hook_history(entries: list[dict]) -> None:
    try:
        os.makedirs(_brief_cache_dir(), exist_ok=True)
        path = _hook_history_path()
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries[-_HOOK_HISTORY_MAX:], f)
        os.replace(tmp, path)
    except Exception:
        return


def _record_hook(hook: str, body: str, content_type: str = "") -> None:
    """Append a new hook to the rolling history."""
    entries = _read_hook_history()
    entries.append({
        "hook": hook,
        "body": body,
        "content_type": content_type.lower().strip(),
        "ts": time.time(),
    })
    _write_hook_history(entries)


def _random_recent_health_brief() -> Optional[dict]:
    """Pick a random recent hook from history and return as a normalized brief payload.

    Returns None if fewer than 3 hooks exist (not enough variety to rotate)."""
    import random as _rand
    entries = _read_hook_history()
    usable = [e for e in entries if e.get("hook") and e.get("body")]
    if len(usable) < 3:
        return None
    # Pick from the last 5 (most recent, highest quality)
    pool = usable[-5:]
    pick = _rand.choice(pool)
    return {
        "tip": pick["hook"],
        "extra": pick["body"],
        "stat": "",
        "routine": [],
        "trend": None,
        "content_type": pick.get("content_type", ""),
    }


def _recent_hooks_for_prompt(limit: int = 7) -> str:
    """Format recent hooks as a dedup block for the user prompt."""
    entries = _read_hook_history()
    if not entries:
        return ""
    recent = entries[-limit:]
    lines = [f'- "{e["hook"]}"' for e in recent if e.get("hook")]
    if not lines:
        return ""
    return "RECENTLY USED HOOKS (do NOT repeat or closely paraphrase any of these):\n" + "\n".join(lines)


def _next_content_type() -> str:
    """Pick the least-recently-used content type to ensure rotation."""
    entries = _read_hook_history()
    # Find which type was used least recently
    last_used: dict[str, float] = {ct: 0.0 for ct in _CONTENT_TYPES}
    for e in entries:
        ct = e.get("content_type", "")
        if ct in last_used:
            last_used[ct] = max(last_used[ct], e.get("ts", 0))
    # Return the type with the oldest (or zero) timestamp
    return min(last_used, key=last_used.get)


def _detect_content_type(hook: str) -> str:
    """Best-effort detection of which content type a hook falls into."""
    hook_lower = hook.lower()
    # Celebrity/authority signals
    celeb_signals = ["doesn't", "doesn't", "stuck with", "swears by", "routine",
                     "athlete", "founder", "ceo", "coach", "trainer"]
    if any(s in hook_lower for s in celeb_signals):
        return "celebrity"
    # Psychology signals
    psych_signals = ["brain", "mind", "focus", "attention", "habit", "thought",
                     "feel", "mood", "dopamine", "cortisol", "stress", "anxiety",
                     "psychology", "why you"]
    if any(s in hook_lower for s in psych_signals):
        return "psychology"
    # Shortcut signals
    shortcut_signals = ["faster", "shortcut", "cheat", "hack", "skip", "instead",
                        "works better", "more than", "less than", "secret", "trick"]
    if any(s in hook_lower for s in shortcut_signals):
        return "shortcut"
    return "relatable"


def _time_of_day_label() -> str:
    """Return morning/afternoon/evening based on server local time."""
    from datetime import datetime as _dt
    hour = _dt.now().hour
    if hour < 12:
        return "morning"
    elif hour < 17:
        return "afternoon"
    return "evening"


def clear_market_pulse_cache() -> dict:
    """Clear only Market Pulse (dashboard wealth brief) entries from caches."""
    cleared = 0
    keys_to_remove = [k for k in _BRIEF_CACHE if k.startswith("wealth_brief:")]
    for k in keys_to_remove:
        _BRIEF_CACHE.pop(k, None)
        cleared += 1
    file_cache = _read_brief_file_cache()
    file_keys = [k for k in file_cache if k.startswith("wealth_brief:") or k.startswith("wealth_brief_last_open:")]
    for k in file_keys:
        file_cache.pop(k, None)
        cleared += 1
    if file_keys:
        _write_brief_file_cache(file_cache)
    response_cache = None
    try:
        from flask import current_app
        response_cache = current_app.extensions.get("dashboard_response_cache")
    except Exception:
        pass
    if isinstance(response_cache, dict):
        resp_keys = [k for k in response_cache if "wealth" in k.lower() or "dashboard" in k.lower()]
        for k in resp_keys:
            response_cache.pop(k, None)
            cleared += 1
    return {"cleared": cleared}


def clear_market_pulse_headlines() -> dict:
    """Clear Market Pulse headlines/summary cache but preserve last-open watchlists."""
    cleared = 0
    # Clear in-memory brief cache (headlines only, not last-open lists)
    keys_to_remove = [k for k in _BRIEF_CACHE if k.startswith("wealth_brief:") and not k.startswith("wealth_brief_last_open:")]
    for k in keys_to_remove:
        _BRIEF_CACHE.pop(k, None)
        cleared += 1
    # Clear file-backed brief cache (headlines only, preserve last-open lists)
    file_cache = _read_brief_file_cache()
    file_keys = [k for k in file_cache if k.startswith("wealth_brief:") and not k.startswith("wealth_brief_last_open:")]
    for k in file_keys:
        file_cache.pop(k, None)
        cleared += 1
    if file_keys:
        _write_brief_file_cache(file_cache)
    # Clear dashboard response cache so stale headlines aren't served
    response_cache = None
    try:
        from flask import current_app
        response_cache = current_app.extensions.get("dashboard_response_cache")
    except Exception:
        pass
    if isinstance(response_cache, dict):
        resp_keys = [k for k in response_cache if "wealth" in k.lower() or "dashboard" in k.lower()]
        for k in resp_keys:
            response_cache.pop(k, None)
            cleared += 1
    return {"cleared": cleared}


def clear_brief_cache_keys(keys: list[str]) -> dict:
    """Clear specific brief cache keys from memory and file-backed storage."""
    targets = {str(key).strip() for key in (keys or []) if str(key).strip()}
    if not targets:
        return {"cleared": 0}
    cleared = 0
    for key in list(targets):
        if key in _BRIEF_CACHE:
            _BRIEF_CACHE.pop(key, None)
            cleared += 1
    file_cache = _read_brief_file_cache()
    file_hit = False
    for key in list(targets):
        if key in file_cache:
            file_cache.pop(key, None)
            cleared += 1
            file_hit = True
    if file_hit:
        _write_brief_file_cache(file_cache)
    return {"cleared": cleared}


def clear_ai_cache() -> dict:
    """Clear in-memory and file-backed AI caches used across desks."""
    counts = {
        "brief_cache": len(_BRIEF_CACHE),
        "watchlist_cache": len(_WATCHLIST_CACHE),
        "options_cache": len(_OPTIONS_DESK_V1_CACHE),
        "swings_cache": len(_SWINGS_DESK_V1_CACHE),
        "investments_cache": len(_INVESTMENTS_DESK_V1_CACHE),
        "swings_watchlist_cache": len(_SWINGS_WATCHLIST_CACHE),
    }
    _BRIEF_CACHE.clear()
    _WATCHLIST_CACHE.clear()
    _OPTIONS_DESK_V1_CACHE.clear()
    _SWINGS_DESK_V1_CACHE.clear()
    _INVESTMENTS_DESK_V1_CACHE.clear()
    _SWINGS_WATCHLIST_CACHE.clear()
    _write_brief_file_cache({})
    _write_desk_file_cache({})
    counts["brief_file_cache_cleared"] = True
    counts["desk_file_cache_cleared"] = True
    return counts

def _read_brief_file_entry(key: str) -> Optional[tuple[float, Any]]:
    cache = _read_brief_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    if not isinstance(ts, (int, float)):
        return None
    ttl = _brief_cache_ttl(key)
    if ttl <= 0 or (time.time() - ts) >= ttl:
        cache.pop(key, None)
        _write_brief_file_cache(cache)
        return None
    return ts, entry.get("value")

def _write_brief_file_entry(key: str, value: Any, timestamp: float | None = None) -> None:
    cache = _read_brief_file_cache()
    cache[key] = {"timestamp": float(timestamp if timestamp is not None else time.time()), "value": value}
    _write_brief_file_cache(cache)

def _delete_brief_file_entry(key: str) -> None:
    cache = _read_brief_file_cache()
    if key in cache:
        cache.pop(key, None)
        _write_brief_file_cache(cache)

def _read_desk_file_entry(key: str, ttl: float) -> Optional[tuple[float, Any]]:
    cache = _read_desk_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    if not isinstance(ts, (int, float)):
        return None
    if ttl <= 0 or (time.time() - ts) >= ttl:
        cache.pop(key, None)
        _write_desk_file_cache(cache)
        return None
    return ts, entry.get("value")

def _read_desk_file_entry_allow_stale(key: str) -> Optional[tuple[float, Any]]:
    cache = _read_desk_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    if not isinstance(ts, (int, float)):
        return None
    return ts, entry.get("value")

def _write_desk_file_entry(key: str, value: Any, timestamp: float | None = None) -> None:
    cache = _read_desk_file_cache()
    cache[key] = {"timestamp": float(timestamp if timestamp is not None else time.time()), "value": value}
    _write_desk_file_cache(cache)

def _delete_desk_file_entry(key: str) -> None:
    cache = _read_desk_file_cache()
    if key in cache:
        cache.pop(key, None)
        _write_desk_file_cache(cache)

def _cached_desk_snapshot_allow_stale(
    cache_store: dict[str, tuple[float, Any]],
    cache_key: str,
    max_age: float | None = None,
) -> Optional[tuple[float, Any]]:
    cached = cache_store.get(cache_key)
    if isinstance(cached, tuple) and len(cached) == 2:
        ts, payload = cached
        if isinstance(ts, (int, float)):
            if max_age is not None and (time.time() - ts) > max_age:
                return None
            return float(ts), payload
    file_cached = _read_desk_file_entry_allow_stale(cache_key)
    if not file_cached:
        return None
    ts, payload = file_cached
    if max_age is not None and (time.time() - ts) > max_age:
        return None
    return ts, payload

def _options_payload_is_usable(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    plans = payload.get("plans") or []
    candidates = payload.get("candidates") or []
    levels = payload.get("levels") or []
    return bool(plans) or bool(candidates and levels)

def _swings_payload_is_usable(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    return bool(payload.get("watchlist_updates") or payload.get("ai_suggestions"))

def _investments_payload_is_usable(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    holdings = payload.get("holdings")
    if isinstance(holdings, list) and holdings:
        return True
    allocation = payload.get("allocation")
    if isinstance(allocation, dict):
        biases = allocation.get("biases")
        rationale = (allocation.get("rationale") or "").strip()
        if isinstance(biases, list) and biases and rationale:
            return True
    return False

def _read_last_open_lists(key: str) -> Optional[dict]:
    cache = _read_brief_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    if not isinstance(ts, (int, float)):
        return None
    if (time.time() - ts) > _LAST_OPEN_TTL:
        cache.pop(key, None)
        _write_brief_file_cache(cache)
        return None
    value = entry.get("value")
    return value if isinstance(value, dict) else None

def _write_last_open_lists(key: str, value: dict) -> None:
    cache = _read_brief_file_cache()
    cache[key] = {"timestamp": time.time(), "value": value}
    _write_brief_file_cache(cache)

def last_open_wealth_lists(wealth_profile: str, tickers: str) -> Optional[dict]:
    return _read_last_open_lists(_last_open_cache_key(wealth_profile, tickers))

def last_open_wealth_timestamp(wealth_profile: str, tickers: str) -> Optional[float]:
    key = _last_open_cache_key(wealth_profile, tickers)
    cache = _read_brief_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    if not isinstance(ts, (int, float)):
        return None
    if (time.time() - ts) > _LAST_OPEN_TTL:
        cache.pop(key, None)
        _write_brief_file_cache(cache)
        return None
    return ts

def _markets_closed(summary: str) -> bool:
    lowered = (summary or "").lower()
    if "closed" not in lowered:
        return False
    return "market" in lowered or "markets" in lowered or "holiday" in lowered

def _has_valid_pulse_tickers(watch_list: list) -> bool:
    """Return True if at least one entry has a valid-format ticker."""
    if not watch_list:
        return False
    for item in watch_list:
        if isinstance(item, dict):
            t = (item.get("ticker") or "").strip().upper()
            if t and _OPTIONS_TICKER_PATTERN.match(t) and t not in _TICKER_STOPWORDS:
                return True
    return False

def _apply_last_open_lists(note: dict, profile: str, tickers: str) -> dict:
    if not isinstance(note, dict):
        return note
    summary = (note.get("summary") or "").strip()
    key = _last_open_cache_key(profile, tickers)
    # Use actual market status instead of relying solely on the summary text,
    # because _normalize_market_pulse may have already stripped "closed"
    # language from the summary before this function is called.
    now_et = datetime.now(ET_ZONE)
    market_currently_closed = not _is_market_open(now_et)
    if market_currently_closed or _markets_closed(summary):
        last_open = _read_last_open_lists(key)
        if last_open:
            note["long_watch"] = last_open.get("long_watch") or []
            note["short_watch"] = last_open.get("short_watch") or []
        return note
    if not (note.get("long_watch") or note.get("short_watch")):
        last_open = _read_last_open_lists(key)
        if last_open:
            note["long_watch"] = last_open.get("long_watch") or []
            note["short_watch"] = last_open.get("short_watch") or []
    # Only overwrite last-open cache if new lists contain at least one valid ticker
    new_longs = note.get("long_watch") or []
    new_shorts = note.get("short_watch") or []
    if _has_valid_pulse_tickers(new_longs) or _has_valid_pulse_tickers(new_shorts):
        _write_last_open_lists(
            key,
            {"long_watch": note.get("long_watch") or [], "short_watch": note.get("short_watch") or []},
        )
    return note

def cached_brief_snapshot(key: str) -> Optional[Any]:
    cached = _BRIEF_CACHE.get(key)
    if not cached:
        cached = _read_brief_file_entry(key)
        if cached:
            _BRIEF_CACHE[key] = cached
        else:
            return None
    ttl = _brief_cache_ttl(key)
    if ttl <= 0:
        return None
    cached_at, value = cached
    if (time.time() - cached_at) >= ttl:
        _BRIEF_CACHE.pop(key, None)
        _delete_brief_file_entry(key)
        return None
    return value

def cached_brief_snapshot_allow_stale(key: str) -> Optional[Any]:
    cached = _BRIEF_CACHE.get(key)
    if cached:
        return cached[1]
    cache = _read_brief_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    value = entry.get("value")
    if not isinstance(ts, (int, float)):
        return value if value is not None else None
    if value is not None:
        _BRIEF_CACHE[key] = (ts, value)
    return value

def cached_brief_timestamp_allow_stale(key: str) -> Optional[float]:
    cached = _BRIEF_CACHE.get(key)
    if cached:
        return cached[0]
    cache = _read_brief_file_cache()
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")
    return ts if isinstance(ts, (int, float)) else None

def _cached_brief(
    key: str,
    generator,
    *,
    force_refresh: bool = False,
    preserve_existing_on_refresh_failure: bool = False,
):
    previous_value = None
    previous_ts = None
    if force_refresh:
        previous_value = cached_brief_snapshot_allow_stale(key)
        previous_ts = cached_brief_timestamp_allow_stale(key)
        _BRIEF_CACHE.pop(key, None)
        _delete_brief_file_entry(key)
    else:
        snapshot = cached_brief_snapshot(key)
        if snapshot is not None:
            if _ai_logging_enabled():
                _ai_log_info("brief cache hit key=%s req_id=%s", key, _new_request_id("brief"))
            return snapshot
        inflight = None
        with _BRIEF_INFLIGHT_LOCK:
            inflight = _BRIEF_INFLIGHT.get(key)
        if inflight:
            inflight.wait(6.0)
            snapshot = cached_brief_snapshot(key)
            if snapshot is not None:
                if _ai_logging_enabled():
                    _ai_log_info("brief cache wait hit key=%s req_id=%s", key, _new_request_id("brief"))
                return snapshot
    created = False
    with _BRIEF_INFLIGHT_LOCK:
        inflight = _BRIEF_INFLIGHT.get(key)
        if inflight is None:
            inflight = threading.Event()
            _BRIEF_INFLIGHT[key] = inflight
            created = True
    try:
        result = generator()
        cacheable = True
        value = result
        if isinstance(result, tuple):
            value, cacheable = result
        ttl = _brief_cache_ttl(key)
        if cacheable and ttl > 0:
            ts = time.time()
            _BRIEF_CACHE[key] = (ts, value)
            _write_brief_file_entry(key, value, timestamp=ts)
            return value
        if force_refresh and preserve_existing_on_refresh_failure and previous_value is not None and ttl > 0:
            restored_ts = previous_ts if isinstance(previous_ts, (int, float)) else time.time()
            _BRIEF_CACHE[key] = (restored_ts, previous_value)
            _write_brief_file_entry(key, previous_value, timestamp=restored_ts)
            return previous_value
        return value
    except Exception:
        ttl = _brief_cache_ttl(key)
        if force_refresh and preserve_existing_on_refresh_failure and previous_value is not None and ttl > 0:
            restored_ts = previous_ts if isinstance(previous_ts, (int, float)) else time.time()
            _BRIEF_CACHE[key] = (restored_ts, previous_value)
            _write_brief_file_entry(key, previous_value, timestamp=restored_ts)
        raise
    finally:
        if created:
            inflight.set()
            with _BRIEF_INFLIGHT_LOCK:
                _BRIEF_INFLIGHT.pop(key, None)

# Promotional / trade-suggestive language filter for watchlist catalysts.
# Allows "trading" (as in "trading higher") but catches actionable directives
# that shouldn't appear in catalysts.
_CATALYST_TRADE_RE = re.compile(
    r"\b("
    r"buy now|sell now|go long|go short|add here|trim here|"
    r"setup|entry|target|stop(?:\s+loss)?|"
    r"short squeeze|breakout|don't miss|act fast|"
    r"position|signal"
    r")\b",
    re.IGNORECASE,
)

# Vague filler phrases that add no informational value for users.
# If the ENTIRE catalyst is essentially one of these, replace it.
_CATALYST_VAGUE_RE = re.compile(
    r"^("
    r"(strong|positive|solid|recent|continued)\s+(performance|momentum|strength|gains|moves?)"
    r"|market dynamics"
    r"|industry tailwinds"
    r"|current (market\s+)?conditions"
    r"|favorable (market\s+)?(conditions|dynamics|environment)"
    r"|benefiting\s+(from\s+)?(current|recent)\s+(market\s+)?(dynamics|conditions|trends)"
    r"|monitoring\s+(price\s+)?action"
    r"|price\s+action"
    r")\.?$",
    re.IGNORECASE,
)

_CATALYST_VAGUE_CONTAINS_RE = re.compile(
    r"\b("
    r"market dynamics|industry tailwinds|positive momentum|current conditions|"
    r"recent strength|recent gains|strong performance|solid performance|"
    r"benefiting from the environment|benefiting from current conditions|"
    r"price action|monitoring price action"
    r")\b",
    re.IGNORECASE,
)

_CATALYST_SPECIFIC_RE = re.compile(
    r"\b("
    r"earnings|guidance|outlook|contract|order|backlog|approval|fda|trial|launch|"
    r"upgrade|downgrade|analyst|price target|buyback|dividend|merger|acquisition|"
    r"partnership|deal|settlement|lawsuit|court|tariff|rates?|yield|cpi|ppi|"
    r"jobs|payrolls|inflation|opec|oil|gas|ceasefire|strait|hormuz|geopolit|"
    r"credit|default|bankruptcy|offering|guidance cut|sector rotation|rotation|"
    r"futures|exports?|imports?|regulatory|probe|investigation|deliveries|"
    r"production|subsidy|grant|bitcoin|ether|gold|treasury|demand|sales"
    r")\b",
    re.IGNORECASE,
)

def wealth_off_hours_mode(now_et: Optional[datetime] = None) -> Optional[str]:
    current = now_et or datetime.now(ET_ZONE)
    if current.weekday() >= 5:
        if current.weekday() == 5 and current.hour < 4:
            return "full_closed"
        return "weekend"
    if _is_market_holiday(current.date()):
        if current.hour < 4:
            return "full_closed"
        return "holiday"
    if _is_market_open(current):
        return None
    if _is_full_closed_window(current):
        return "full_closed"
    if current.hour < 9 or (current.hour == 9 and current.minute < 30):
        return "pre_market"
    return "post_market"

def daily_wealth_brief(
    wealth_profile: str,
    tickers: str,
    source: str | None = None,
    *,
    force_refresh: bool = False,
    preserve_cached_on_failure: bool = False,
) -> dict:
    """Simple-market digest for the dashboard."""
    profile = (wealth_profile or "foundation").strip().lower() or "foundation"
    tickers_value = (tickers or "").strip()
    cache_key = wealth_brief_cache_key(profile, tickers_value)
    now_et = datetime.now(ET_ZONE)
    market_open = _is_market_open(now_et)
    full_closed = _is_full_closed_window(now_et)
    extended_session = not market_open and not full_closed
    if market_open:
        cached = cached_brief_snapshot_allow_stale(cache_key)
        if isinstance(cached, dict):
            cached_summary = (cached.get("summary") or "").strip()
            cached_ts = cached_brief_timestamp_allow_stale(cache_key)
            open_time = datetime.now(ET_ZONE).replace(hour=9, minute=30, second=0, microsecond=0)
            stale_due_to_closed = _summary_mentions_closed(cached_summary) or "most recent session" in cached_summary.lower()
            stale_due_to_time = isinstance(cached_ts, (int, float)) and cached_ts < open_time.timestamp()
            if stale_due_to_closed or stale_due_to_time:
                if _ai_logging_enabled():
                    _ai_log_info(
                        "dashboard wealth cache bypass market_open=true stale_closed=%s stale_time=%s ts=%s",
                        stale_due_to_closed,
                        stale_due_to_time,
                        cached_ts,
                    )
                _BRIEF_CACHE.pop(cache_key, None)
                _delete_brief_file_entry(cache_key)

    def _looks_like_refusal(note: str) -> bool:
        if not note:
            return True
        lowered = note.lower()
        refusal_markers = [
            "i don't have access",
            "training data has a cutoff",
            "cannot browse the internet",
            "provide me with",
            "could you provide",
            "timing mismatch",
            "timing issue",
            "search result provided is from",
            "search results provided do not contain real-time",
            "requested json market pulse output",
            "cannot provide the requested json",
            "i cannot accurately describe",
            "if you share those details",
            "i appreciate the detailed request",
            "need to be transparent",
            "critical limitation",
            "if you meant a different date",
            "please clarify",
            "can't access real-time",
            "cannot access real-time",
            "don't have real-time",
            "do not contain real-time equity market data",
            # Additional Sonar/LLM refusal patterns
            "i'm unable to",
            "i am unable to",
            "as an ai",
            "as a language model",
            "my training data",
            "i don't have the ability",
            "i do not have the ability",
            "i cannot provide real-time",
            "i can't provide real-time",
            "unable to retrieve",
            "unable to access",
            "i apologize, but i",
            "i'm sorry, but i",
            "unfortunately, i cannot",
            "unfortunately, i can't",
            "beyond my capabilities",
            "outside my capabilities",
            "knowledge cutoff",
        ]
        return any(marker in lowered for marker in refusal_markers)

    def _generate():
        req_id = _new_request_id("dash_wealth")
        started = time.monotonic()
        _ai_log_info(
            "dashboard wealth start profile=%s tickers=%s source=%s req_id=%s",
            profile,
            tickers_value or "none",
            source or "dashboard_wealth",
            req_id,
        )
        sonar_note: dict | str = {}
        if _ai_logging_enabled():
            _ai_log_info(
                "dashboard wealth source=Sonar attempt profile=%s source_tag=%s req_id=%s",
                profile,
                source or "dashboard_wealth",
                req_id,
            )
        try:
            sonar_note = _perplexity_market_context(source=source, request_id=req_id, profile=profile)
        except Exception as exc:
            logger.warning("perplexity market context failed: %s", exc)
            logger.warning("sonar fallback source=%s reason=market_context_error", source or "dashboard_wealth")
            sonar_note = {}
        normalized_note = _normalize_market_pulse(sonar_note)
        normalized_note = _apply_last_open_lists(normalized_note, profile, tickers_value)
        summary = normalized_note.get("summary") or ""
        as_of_et = normalized_note.get("as_of_et") or ""
        _longs_raw = [t.get("ticker", "?") for t in (normalized_note.get("long_watch") or []) if isinstance(t, dict)]
        _shorts_raw = [t.get("ticker", "?") for t in (normalized_note.get("short_watch") or []) if isinstance(t, dict)]
        _ai_log_snippet(
            f"dashboard wealth normalized source=Sonar req_id={req_id} longs={_longs_raw} shorts={_shorts_raw}",
            summary,
        )
        # Safety net: reject "market(s)...closed" before 4pm ET on weekdays,
        # or "closed...holiday" on a non-holiday.
        _now_safety = datetime.now(ET_ZONE)
        _h = _now_safety.hour
        _closed_ok = _h >= 16 or _h < 4 or _now_safety.weekday() >= 5 or _is_market_holiday(_now_safety.date())
        _reject_closed = _summary_mentions_closed(summary) and not _closed_ok
        _reject_holiday = _summary_mentions_holiday(summary) and not _is_market_holiday(_now_safety.date())
        if _reject_closed or _reject_holiday:
            if _ai_logging_enabled():
                _ai_log_info(
                    "dashboard wealth headline_rejected source=sonar closed=%s holiday=%s summary=%r",
                    _reject_closed,
                    _reject_holiday,
                    summary[:180],
                )
            normalized_note["summary"] = ""
            summary = ""
        if market_open:
            as_of_date = _as_of_et_to_date(as_of_et) or _summary_as_of_date(summary)
            today = datetime.now(ET_ZONE).date()
            if as_of_date and as_of_date < today:
                if _ai_logging_enabled():
                    _ai_log_info(
                        "dashboard wealth stale_as_of_date source=sonar as_of=%s summary=%r",
                        as_of_date.isoformat(),
                        summary[:180],
                    )
                normalized_note["summary"] = ""
                summary = ""
        if not summary and extended_session:
            normalized_note = _clear_market_pulse_content(normalized_note)
            summary = ""
        if summary and not _looks_like_refusal(summary):
            if _ai_logging_enabled():
                duration_ms = int((time.monotonic() - started) * 1000)
                _final_longs = [t.get("ticker", "?") for t in (normalized_note.get("long_watch") or []) if isinstance(t, dict)]
                _final_shorts = [t.get("ticker", "?") for t in (normalized_note.get("short_watch") or []) if isinstance(t, dict)]
                _ai_log_info(
                    "dashboard wealth ACCEPTED source=Sonar req_id=%s longs=%s shorts=%s summary=%r",
                    req_id,
                    _final_longs,
                    _final_shorts,
                    summary[:180],
                )
            return normalized_note, True
        if _ai_logging_enabled():
            _refusal = _looks_like_refusal(summary) if summary else False
            _ai_log_info(
                "dashboard wealth REJECTED source=Sonar req_id=%s refusal=%s empty=%s summary=%r",
                req_id,
                _refusal,
                not summary,
                (summary or "")[:180],
            )
        safe_note: dict | str = {}
        if _ai_logging_enabled():
            _ai_log_info(
                "dashboard wealth source=Sonar_safe_lite attempt profile=%s source_tag=%s req_id=%s",
                profile,
                source or "dashboard_wealth",
                req_id,
            )
        try:
            safe_note = _perplexity_market_context_safe_lite(source=source, request_id=req_id)
        except Exception as exc:
            logger.warning("perplexity market context safe-lite failed: %s", exc)
            if _ai_logging_enabled():
                _ai_log_info(
                    "dashboard wealth source=Sonar_safe_lite failed profile=%s source_tag=%s req_id=%s error=%s",
                    profile,
                    source or "dashboard_wealth",
                    req_id,
                    exc,
                )
            safe_note = {}
        normalized_safe = _normalize_market_pulse(safe_note)
        normalized_safe = _apply_last_open_lists(normalized_safe, profile, tickers_value)
        safe_summary = normalized_safe.get("summary") or ""
        safe_as_of_et = normalized_safe.get("as_of_et") or ""
        _longs_safe = [t.get("ticker", "?") for t in (normalized_safe.get("long_watch") or []) if isinstance(t, dict)]
        _shorts_safe = [t.get("ticker", "?") for t in (normalized_safe.get("short_watch") or []) if isinstance(t, dict)]
        _ai_log_snippet(
            f"dashboard wealth normalized source=Sonar_safe_lite req_id={req_id} longs={_longs_safe} shorts={_shorts_safe}",
            safe_summary,
        )
        _now_safe = datetime.now(ET_ZONE)
        _h_safe = _now_safe.hour
        _closed_ok_safe = _h_safe >= 16 or _h_safe < 4 or _now_safe.weekday() >= 5 or _is_market_holiday(_now_safe.date())
        _reject_closed_safe = _summary_mentions_closed(safe_summary) and not _closed_ok_safe
        _reject_holiday_safe = _summary_mentions_holiday(safe_summary) and not _is_market_holiday(_now_safe.date())
        if _reject_closed_safe or _reject_holiday_safe:
            if _ai_logging_enabled():
                _ai_log_info(
                    "dashboard wealth headline_rejected source=sonar_safe_lite closed=%s holiday=%s summary=%r",
                    _reject_closed_safe,
                    _reject_holiday_safe,
                    safe_summary[:180],
                )
            normalized_safe["summary"] = ""
            safe_summary = ""
        if market_open:
            as_of_date = _as_of_et_to_date(safe_as_of_et) or _summary_as_of_date(safe_summary)
            today = datetime.now(ET_ZONE).date()
            if as_of_date and as_of_date < today:
                if _ai_logging_enabled():
                    _ai_log_info(
                        "dashboard wealth stale_as_of_date source=sonar_safe_lite as_of=%s summary=%r",
                        as_of_date.isoformat(),
                        safe_summary[:180],
                    )
                normalized_safe["summary"] = ""
                safe_summary = ""
        if not safe_summary and extended_session:
            normalized_safe = _clear_market_pulse_content(normalized_safe)
            safe_summary = ""
        if safe_summary and not _looks_like_refusal(safe_summary):
            if _ai_logging_enabled():
                _final_longs_safe = [t.get("ticker", "?") for t in (normalized_safe.get("long_watch") or []) if isinstance(t, dict)]
                _final_shorts_safe = [t.get("ticker", "?") for t in (normalized_safe.get("short_watch") or []) if isinstance(t, dict)]
                _ai_log_info(
                    "dashboard wealth ACCEPTED source=Sonar_safe_lite req_id=%s longs=%s shorts=%s summary=%r",
                    req_id,
                    _final_longs_safe,
                    _final_shorts_safe,
                    safe_summary[:180],
                )
            return normalized_safe, True
        if _ai_logging_enabled():
            _ai_log_info(
                "dashboard wealth REJECTED source=Sonar_safe_lite req_id=%s summary=%r",
                req_id,
                (safe_summary or "")[:180],
            )
        # Do not cache the fallback so each dashboard load retries Perplexity until it recovers.
        logger.warning("sonar fallback source=%s reason=market_context_refusal", source or "dashboard_wealth")
        fallback_note = _fallback_market_brief(profile=profile)
        fallback_note = _apply_last_open_lists(fallback_note, profile, tickers_value)
        if _ai_logging_enabled():
            duration_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info(
                "dashboard wealth fallback provider=openai profile=%s source_tag=%s duration_ms=%s req_id=%s",
                profile,
                source or "dashboard_wealth",
                duration_ms,
                req_id,
            )
            _ai_log_info(
                "dashboard wealth source=OpenAI profile=%s source_tag=%s duration_ms=%s req_id=%s",
                profile,
                source or "dashboard_wealth",
                duration_ms,
                req_id,
            )
        if market_open and _summary_mentions_closed(fallback_note.get("summary") or ""):
            if _ai_logging_enabled():
                _ai_log_info(
                    "dashboard wealth market_closed_during_open source=fallback summary=%r",
                    (fallback_note.get("summary") or "")[:180],
                )
            fallback_note = _clear_market_pulse_content(fallback_note)
            return fallback_note, False
        if market_open:
            fallback_summary = (fallback_note.get("summary") or "").strip()
            as_of_date = _as_of_et_to_date(fallback_note.get("as_of_et")) or _summary_as_of_date(fallback_summary)
            today = datetime.now(ET_ZONE).date()
            if as_of_date and as_of_date < today:
                if _ai_logging_enabled():
                    _ai_log_info(
                        "dashboard wealth stale_as_of_date source=fallback as_of=%s summary=%r",
                        as_of_date.isoformat(),
                        fallback_summary[:180],
                )
                fallback_note = _clear_market_pulse_content(fallback_note)
                return fallback_note, False
        if market_open and not (fallback_note.get("summary") or "").strip():
            fallback_note = _apply_quiet_market_fallback(fallback_note)
        if extended_session and not (fallback_note.get("summary") or "").strip():
            fallback_note = _clear_market_pulse_content(fallback_note)
        return fallback_note, False
    return _cached_brief(
        cache_key,
        _generate,
        force_refresh=force_refresh,
        preserve_existing_on_refresh_failure=preserve_cached_on_failure,
    )


def preload_market_pulse_headlines(
    wealth_profile: str,
    tickers: str,
    source: str | None = None,
) -> dict:
    """Refresh Market Pulse headline content while preserving current watchlists."""
    cache_key = wealth_brief_cache_key(wealth_profile, tickers)
    durable_lists = last_open_wealth_lists(wealth_profile, tickers) or {}
    previous = cached_brief_snapshot_allow_stale(cache_key)
    previous_longs = durable_lists.get("long_watch")
    previous_shorts = durable_lists.get("short_watch")
    if previous_longs is None and isinstance(previous, dict):
        previous_longs = previous.get("long_watch")
    if previous_shorts is None and isinstance(previous, dict):
        previous_shorts = previous.get("short_watch")
    refreshed = daily_wealth_brief(
        wealth_profile,
        tickers,
        source,
        force_refresh=True,
        preserve_cached_on_failure=True,
    )
    if not isinstance(refreshed, dict):
        return refreshed
    merged = dict(refreshed)
    if previous_longs is not None:
        merged["long_watch"] = previous_longs
    if previous_shorts is not None:
        merged["short_watch"] = previous_shorts
    ts = time.time()
    _BRIEF_CACHE[cache_key] = (ts, merged)
    _write_brief_file_entry(cache_key, merged, timestamp=ts)
    return merged

def daily_health_brief(
    health_goal: str,
    fitness_level: str,
    source: str | None = None,
    *,
    force_refresh: bool = False,
    preserve_cached_on_failure: bool = False,
) -> dict:
    """Quick mind-body spark plus a trending headline for the dashboard."""
    goal_value = (health_goal or "recomp").strip()
    level_value = (fitness_level or "intermediate").strip()
    cache_key = health_brief_cache_key(goal_value, level_value)

    def _generate():
        req_id = _new_request_id("dash_health")
        started = time.monotonic()
        schema = '{"hook":"...","body":"..."}'
        system = (
            "You are generating a Mind & Body Pulse for a modern audience that consumes short-form content (TikTok, Instagram, etc.).\n"
            "Audience:\n"
            "- Everyday ambitious people interested in mind, body, and wealth\n"
            "- They enjoy celebrity insights, shortcuts, and interesting observations\n"
            "- They want content that feels fresh, fun, and worth reading daily\n"
            "Tone:\n"
            "- Upbeat, light, and engaging\n"
            "- Effortless, not preachy\n"
            "- Curious, slightly intriguing\n"
            "- Never generic, never coach-like, never lecture-style\n\n"
            "THE CORE RULE — every output must pass this test:\n"
            "'Would I screenshot this or skip it?'\n"
            "If it is just informative → fail. If it creates a thought → pass.\n"
            "You are not generating facts. You are generating realizations.\n\n"
            "HOOK (first line) — CRITICAL:\n"
            "- Must create curiosity or slightly challenge an expectation\n"
            "- Must trigger 'wait... tell me more' energy\n"
            "- NEVER open with 'Did you know' or informational phrasing\n"
            "- NEVER state an obvious fact about a celebrity\n"
            "- The hook should feel like a pattern interrupt — something that breaks the scroll\n\n"
            "BODY (second line) — CRITICAL:\n"
            "- Must reframe the idea, reveal what most people miss, or create a small 'aha'\n"
            "- Must CLOSE the loop — resolve the tension the hook created\n"
            "- Do not just add more information. Add a twist or shift in perspective.\n"
            "- ONE short sentence — never two clauses joined by a comma\n\n"
            "Celebrity rules (when using celebrities):\n"
            "- Do NOT state obvious or widely known facts about them\n"
            "- Extract a non-obvious insight or principle from their approach\n"
            "- Make it transferable to the reader — the reader should think about THEMSELVES\n"
            "- The celebrity is the vehicle, not the point. The insight is the point.\n\n"
            "Style rules:\n"
            "- Max 2-3 short lines total\n"
            "- Under 5 seconds to read\n"
            "- No emojis, no hashtags\n"
            "- Avoid filler or generic wellness language\n"
            "- Avoid: 'try this', 'you should', 'here is how', 'did you know'\n\n"
            "Content mix (rotate naturally):\n"
            "- Celebrity or authority insight (extract a principle, not a fact)\n"
            "- Faster results / shortcut framing (challenge the obvious path)\n"
            "- Psychology or behavior insight (reveal something non-obvious about how we work)\n"
            "- Relatable everyday habits (make the reader feel seen)\n\n"
            "Variation rules:\n"
            "- Each output must feel new and different\n"
            "- Avoid repeating structure or phrasing\n"
            "- Avoid sounding templated\n\n"
            "Guardrails:\n"
            "- Do not fabricate celebrity facts — keep references believable and general\n"
            "- Do not overuse names\n"
            "- Do not exaggerate unrealistically\n"
            "- Keep it clean, credible, and intriguing\n\n"
            "Goal: Make the user feel: 'That changes how I think today'\n\n"
            "QUALITY REFERENCE — every output must match this level:\n"
            '{"hook":"The Rock isn\'t bigger because he eats more.","body":"He\'s bigger because he never misses."}\n'
            '{"hook":"Oprah didn\'t try everything.","body":"She stuck with a few things. That\'s why they worked."}\n'
            '{"hook":"Your brain loves easy wins — even the wrong ones.","body":"That\'s why distractions feel productive in the moment."}\n'
            '{"hook":"Most people think getting in shape is about doing more.","body":"It\'s usually about missing less."}\n'
            '{"hook":"You don\'t need more discipline.","body":"You need fewer decisions."}\n'
            '{"hook":"People chase motivation.","body":"The ones who win remove the need for it."}\n'
            '{"hook":"That \'I\'ll start next week\' thought?","body":"It shows up exactly when progress is about to begin."}\n'
            '{"hook":"You don\'t lose focus all at once.","body":"It slips quietly while you think you\'re still on track."}\n'
            "Notice: hook challenges an assumption or creates curiosity. Body delivers a realization — not more information. "
            "The reader should think about THEMSELVES after reading. Match this quality exactly."
        )
        # Build context-aware user prompt with dedup + rotation + time-of-day
        time_label = _time_of_day_label()
        suggested_type = _next_content_type()
        dedup_block = _recent_hooks_for_prompt(limit=7)

        user_parts = [
            f"Generate a Mind & Body Pulse. Return JSON exactly matching {schema}.",
            f"User goal: {goal_value}. Fitness level: {level_value}.",
            f"Time of day: {time_label}.",
            f"Suggested content type for this rotation: {suggested_type}.",
            "First line must be captivating and feel fresh.",
            "Second line must deliver a quick payoff or insight.",
            "Keep it upbeat, fun, and easy to read.",
            "Avoid generic advice or instructional tone.",
            "Make it feel like something people see on social feeds and want to read.",
        ]
        if dedup_block:
            user_parts.append(dedup_block)
        user = "\n".join(user_parts)

        try:
            if source == "dashboard_health" or _dashboard_health_provider() == "openai":
                raw = complete(system, user, temperature=0.75, source=source)
            else:
                raw = health_complete(system, user, temperature=0.75, source=source or "dashboard_health")
        except Exception as exc:
            logger.warning("health brief request failed: %s", exc)
            return _fallback_health_brief(), False
        text = _clean_json_text(raw)
        try:
            data = json.loads(text)
        except Exception as exc:
            logger.warning("health brief JSON parse failed: %s", exc)
            data = raw
        normalized = _normalize_health_brief(data)
        if normalized.get("tip"):
            # Record the hook for future dedup and rotation tracking
            hook_text = normalized["tip"]
            body_text = normalized.get("extra", "")
            detected_type = _detect_content_type(hook_text)
            _record_hook(hook_text, body_text, detected_type)
            if _ai_logging_enabled():
                duration_ms = int((time.monotonic() - started) * 1000)
                _ai_log_info(
                    "dashboard health source=%s goal=%s level=%s type=%s duration_ms=%s req_id=%s",
                    _dashboard_health_provider() or "unknown",
                    goal_value or "recomp",
                    level_value or "intermediate",
                    detected_type,
                    duration_ms,
                    req_id,
                )
            return normalized, True
        # Do not cache fallback payload so we retry for richer data.
        return _fallback_health_brief(), False

    return _cached_brief(
        cache_key,
        _generate,
        force_refresh=force_refresh,
        preserve_existing_on_refresh_failure=preserve_cached_on_failure,
    )

def cached_daily_wealth_brief(wealth_profile: str, tickers: str) -> Optional[dict]:
    return cached_brief_snapshot(wealth_brief_cache_key(wealth_profile, tickers))

def cached_daily_health_brief(health_goal: str, fitness_level: str) -> Optional[dict]:
    snapshot = cached_brief_snapshot(health_brief_cache_key(health_goal, fitness_level))
    if snapshot is None:
        return None
    # Rotate: 50% chance to serve a random recent hook instead of the current cached one.
    # This makes each page load feel fresh even within the same cache window.
    # Only rotates if we have enough history (3+ hooks).
    import random as _rand
    if _rand.random() < 0.5:
        rotated = _random_recent_health_brief()
        if rotated is not None:
            return rotated
    return snapshot

def _image_payload_to_b64(payload) -> Optional[str]:
    """Normalize OpenAI image payloads to a base64 string."""
    if not payload:
        return None
    b64_data = getattr(payload, "b64_json", None)
    if not b64_data and isinstance(payload, dict):
        b64_data = payload.get("b64_json")
    if b64_data:
        return b64_data
    image_url = getattr(payload, "url", None)
    if not image_url and isinstance(payload, dict):
        image_url = payload.get("url")
    if not image_url:
        return None
    try:
        response = httpx.get(image_url, timeout=10)
        response.raise_for_status()
        return base64.b64encode(response.content).decode("utf-8")
    except Exception as err:
        logger.warning("image download failed url=%s error=%s", image_url, err)
        return None

def _size_to_max_dimension(size: str) -> int:
    if not size:
        return 1024
    if size.lower() == "auto":
        return 1024
    try:
        width_str, height_str = size.lower().split("x")
        return max(int(width_str), int(height_str))
    except Exception:
        return 1024

def _downscale_image(image_bytes: bytes, *, max_dim: int) -> bytes:
    """Resize uploads to fit within max_dim while preserving aspect."""
    if not image_bytes:
        return image_bytes
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img = img.convert("RGB")
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.LANCZOS)
            buffer = BytesIO()
            img.save(buffer, format="PNG")
            buffer.seek(0)
            return buffer.getvalue()
    except Exception as err:
        logger.warning("image resize failed: %s", err)
        return image_bytes


def _prepare_keyai_upload_image(image_bytes: bytes, mime_type: str | None = None) -> Tuple[bytes, str]:
    """Shrink KeyAI reference uploads to keep queue/upload overhead down."""
    if not image_bytes:
        return image_bytes, mime_type or "image/jpeg"
    max_dim = _env_int("KEYAI_UPLOAD_MAX_DIM", 1600)
    quality = max(60, min(95, _env_int("KEYAI_UPLOAD_JPEG_QUALITY", 82)))
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            original_size = img.size
            # Apply EXIF orientation so phone photos aren't sideways
            # after we strip metadata via convert("RGB").
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            resized = False
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.LANCZOS)
                resized = True
            buffer = BytesIO()
            img.save(buffer, format="JPEG", quality=quality, optimize=True)
            optimized = buffer.getvalue()
            optimized_mime = "image/jpeg"
            should_use_optimized = resized or len(optimized) < len(image_bytes)
            if _ai_logging_enabled():
                _ai_log_info(
                    "upload prep original_bytes=%s optimized_bytes=%s original_size=%s final_size=%s resized=%s",
                    len(image_bytes),
                    len(optimized),
                    original_size,
                    img.size,
                    resized,
                )
            if should_use_optimized:
                return optimized, optimized_mime
    except Exception as err:
        logger.warning("upload prep failed; using original image error=%s", err)
    return image_bytes, mime_type or "image/jpeg"


def _prepare_meal_analysis_image(image_bytes: bytes, mime_type: str | None = None) -> Tuple[bytes, str]:
    """Mildly shrink large Meal Lab photos before sending them to the vision model."""
    if not image_bytes:
        return image_bytes, mime_type or "image/jpeg"
    byte_threshold = max(256_000, _env_int("MEAL_IMAGE_COMPRESS_THRESHOLD_BYTES", 1_000_000))
    max_dim = _env_int("MEAL_IMAGE_MAX_DIM", 1280)
    quality = max(70, min(95, _env_int("MEAL_IMAGE_JPEG_QUALITY", 86)))
    if len(image_bytes) < byte_threshold:
        return image_bytes, mime_type or "image/jpeg"
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            original_size = img.size
            img = img.convert("RGB")
            resized = False
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.LANCZOS)
                resized = True
            buffer = BytesIO()
            img.save(buffer, format="JPEG", quality=quality, optimize=True)
            optimized = buffer.getvalue()
            if _ai_logging_enabled():
                _ai_log_info(
                    "Meal image prep original_bytes=%s optimized_bytes=%s original_size=%s final_size=%s resized=%s",
                    len(image_bytes),
                    len(optimized),
                    original_size,
                    img.size,
                    resized,
                )
            if resized or len(optimized) < len(image_bytes):
                return optimized, "image/jpeg"
    except Exception as err:
        logger.warning("Meal image prep failed; using original image error=%s", err)
    return image_bytes, mime_type or "image/jpeg"


def _downscale_b64_image(image_b64: str, *, max_dim: int) -> str:
    if max_dim <= 0:
        return image_b64
    try:
        image_bytes = base64.b64decode(image_b64)
        resized = _downscale_image(image_bytes, max_dim=max_dim)
        return base64.b64encode(resized).decode("utf-8")
    except Exception as err:
        logger.warning("b64 resize failed: %s", err)
        return image_b64

def _image_model_candidates() -> Iterable[str]:
    model = os.getenv("OPENAI_IMAGE_EDIT_MODEL") or ""
    if model:
        yield model

def _image_edit_provider() -> str:
    return (os.getenv("IMAGE_EDIT_PROVIDER") or "").strip().lower()

def _openai_image_configured() -> bool:
    return bool(os.getenv("OPENAI_IMAGE_EDIT_MODEL"))

def _normalized_keyai_provider(value: str | None) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"", "flux", "kontext"}:
        return "flux"
    return normalized

def _keyai_model_configs() -> List[tuple[str, str]]:
    model = (KEYAI_IMAGE_EDIT_MODEL or "").strip()
    if not model:
        return []
    provider = _normalized_keyai_provider(KEYAI_IMAGE_PROVIDER)
    return [(provider, model)]

def _keyai_image_configured() -> bool:
    return bool(os.getenv("KEYAI_API_KEY") and _keyai_model_configs())

# ── fal.ai config ────────────────────────────────────────────────────
_FALAI_MODEL_MAP = {
    "flux-kontext-pro": "fal-ai/flux-pro/kontext",
    "flux-kontext-max": "fal-ai/flux-pro/kontext/max",
    "flux-2-pro": "fal-ai/flux-2-pro/edit",
    "flux-2-max": "fal-ai/flux-2-max/edit",
}

def _falai_image_configured() -> bool:
    return bool(FALAI_API_KEY and (FALAI_IMAGE_EDIT_MODEL or "").strip())

def _falai_model_endpoint() -> str:
    """Map the user-friendly model name to the fal.ai endpoint path."""
    model = (FALAI_IMAGE_EDIT_MODEL or "").strip()
    return _FALAI_MODEL_MAP.get(model, model)

def _falai_headers() -> dict[str, str]:
    if not FALAI_API_KEY:
        raise RuntimeError("FALAI_API_KEY is not configured")
    return {"Authorization": f"Key {FALAI_API_KEY}", "Content-Type": "application/json"}

def _image_provider_sequence() -> List[str]:
    provider = _image_edit_provider()
    if provider == "keyai":
        return ["keyai"] if _keyai_image_configured() else []
    if provider == "falai":
        return ["falai"] if _falai_image_configured() else []
    if provider == "openai":
        return ["openai"] if _openai_image_configured() else []
    # auto: falai first (fastest), then keyai (same flux model, different pipe), then openai
    sequence: List[str] = []
    if _falai_image_configured():
        sequence.append("falai")
    if _keyai_image_configured():
        sequence.append("keyai")
    if _openai_image_configured():
        sequence.append("openai")
    return sequence

def _model_supports_edit(model: str) -> bool:
    # Prefer trying provider-side edit support over maintaining a stale local whitelist.
    # If a model rejects edits, the caller already logs it and falls back to prompt-only.
    return bool((model or "").strip())

def _normalize_image_size(model: str, desired: str | None) -> str:
    normalized = (desired or "").lower()
    if not normalized:
        return "1024x1024"
    allowed = {
        "gpt-image-1": {"1024x1024", "1024x1536", "1536x1024", "auto"},
        "dall-e-2": {"1024x1024", "512x512", "256x256"},
    }
    allowed_sizes = allowed.get(model)
    if allowed_sizes and normalized not in allowed_sizes:
        _ai_log_info("image size=%s unsupported for model=%s; using 1024x1024", normalized, model)
        return "1024x1024"
    return normalized

def _generate_image(prompt: str, reference_photo: bytes | None = None) -> Tuple[Optional[str], Optional[str]]:
    requested_size = os.getenv("IMAGE_EDIT_SIZE", "512x512")
    display_dim = _size_to_max_dimension(requested_size)
    candidates = list(_image_model_candidates())
    if not candidates:
        _ai_log_info("image generation skipped; OPENAI_IMAGE_EDIT_MODEL not configured")
        return None, None
    client = _client()
    last_error: Exception | None = None
    last_model: str | None = None
    reference_notice: Optional[str] = None
    for model in candidates:
        size = _normalize_image_size(model, requested_size)
        server_dim = _size_to_max_dimension(size)
        params = {"model": model, "prompt": prompt, "size": size}
        try:
            response = None
            use_reference = bool(reference_photo) and _model_supports_edit(model)
            if bool(reference_photo) and not use_reference:
                _ai_log_info("image model=%s lacks edit support; using prompt-only render", model)
            if use_reference:
                try:
                    max_dim = server_dim
                    resized = _downscale_image(reference_photo, max_dim=max_dim)
                    image_buffer = BytesIO(resized)
                    image_buffer.name = "reference.png"
                    image_buffer.seek(0)
                    response = client.images.edit(**params, image=image_buffer)
                except Exception as err:
                    logger.warning("image edit failed model=%s error=%s; falling back to prompt-only", model, err)
                    err_text = str(err).lower()
                    if "moderation_blocked" in err_text or "safety_violations" in err_text:
                        reference_notice = "Reference photo could not be used. Showing OpenAI prompt-only fallback preview."
                        _ai_log_info("image edit blocked by safety model=%s; using prompt-only fallback", model)
                    use_reference = False
            if not use_reference:
                try:
                    response = client.images.generate(**params, response_format="b64_json")
                except Exception as err:
                    err_text = str(err).lower()
                    if "response_format" in err_text or "unknown parameter" in err_text:
                        _ai_log_info("image model=%s does not support response_format, retrying", model)
                        response = client.images.generate(**params)
                    else:
                        raise
            payload = response.data[0] if response and response.data else None
            image_b64 = _image_payload_to_b64(payload)
            if image_b64 and display_dim < server_dim:
                image_b64 = _downscale_b64_image(image_b64, max_dim=display_dim)
            return image_b64, reference_notice
        except Exception as err:
            last_error = err
            last_model = model
            logger.warning("image generation failed model=%s error=%s", model, err)
            continue
    if last_error:
        logger.warning(
            "image generation exhausted model=%s prompt_snippet=%s error=%s",
            last_model,
            prompt[:60],
            last_error,
        )
    return None, reference_notice

def _keyai_headers() -> dict[str, str]:
    api_key = os.getenv("KEYAI_API_KEY")
    if not api_key:
        raise RuntimeError("KEYAI_API_KEY is not configured")
    return {"Authorization": f"Bearer {api_key}"}

def _keyai_upload_reference(photo_bytes: bytes, mime_type: str | None = None) -> Optional[str]:
    """Upload the member-supplied image so KeyAI can reference it."""
    photo_bytes, mime_type = _prepare_keyai_upload_image(photo_bytes, mime_type)
    try:
        encoded = base64.b64encode(photo_bytes).decode("ascii")
    except Exception:
        logger.exception("failed base64 encoding for KeyAI upload")
        return None
    mime = mime_type or "image/jpeg"
    _ai_log_info("KeyAI upload start bytes=%s mime=%s", len(photo_bytes or b""), mime)
    payload = {
        "base64Data": f"data:{mime};base64,{encoded}",
        "uploadPath": "upliftpal/vision",
        "fileName": f"upliftpal-{int(time.time())}.png",
    }
    try:
        response = httpx.post(KEYAI_UPLOAD_ENDPOINT, headers=_keyai_headers(), json=payload, timeout=45)
        response.raise_for_status()
        body = response.json()
    except Exception as exc:
        logger.warning("KeyAI upload failed: %s", exc)
        return None
    code = body.get("code", 200)
    success = body.get("success", True)
    if not success or code != 200:
        msg = body.get("msg", "KeyAI upload failed")
        if code == 401:
            raise KeyAIAuthError(msg)
        logger.warning("KeyAI upload error code=%s msg=%s payload=%s", code, msg, body)
        return None
    data = body.get("data") or {}
    download_url = data.get("downloadUrl")
    if not download_url:
        logger.warning("KeyAI upload missing downloadUrl payload=%s", body)
    else:
        _ai_log_info("KeyAI upload success has_download_url=%s", bool(download_url))
    return download_url

def _keyai_fetch_image(url: str) -> Optional[str]:
    try:
        response = httpx.get(url, timeout=60)
        response.raise_for_status()
        return base64.b64encode(response.content).decode("ascii")
    except Exception as exc:
        logger.warning("KeyAI image download failed url=%s error=%s", url, exc)
        return None


def _keyai_poll_sleep(attempt: int, default_delay: float) -> float:
    """Front-load polls so fast KeyAI completions are detected sooner."""
    if attempt < 5:
        return 1.0
    if attempt < 10:
        return 2.0
    return max(default_delay, 4.5)


def _keyai_poll_result(
    task_id: str,
    *,
    attempts: int = 20,
    delay: float = 3.0,
    deadline: float | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Poll KeyAI for task completion.

    If *deadline* is provided (a ``time.time()`` wall-clock value), the loop
    will keep polling until the deadline is reached instead of relying solely
    on the attempt count.  This ensures the poll phase fills the available
    time budget (e.g. 85 s) regardless of how long upload / job-creation took.
    """
    params = {"taskId": task_id}
    last_status = None
    last_error_message = None
    attempt = 0
    while True:
        # Decide whether to keep going: honour both attempt cap AND deadline.
        if deadline is not None:
            if time.time() >= deadline:
                break
        else:
            if attempt >= attempts:
                break
        try:
            # Per-request timeout: at most the remaining budget, capped at 30 s.
            req_timeout = 30.0
            if deadline is not None:
                req_timeout = min(req_timeout, max(deadline - time.time(), 2.0))
            response = httpx.get(
                f"{KEYAI_API_BASE}/api/v1/flux/kontext/record-info",
                params=params,
                headers=_keyai_headers(),
                timeout=req_timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            logger.warning("KeyAI status check failed task_id=%s attempt=%s error=%s", task_id, attempt + 1, exc)
            sleep_dur = _keyai_poll_sleep(attempt, delay)
            if deadline is not None:
                sleep_dur = min(sleep_dur, max(deadline - time.time(), 0))
            if sleep_dur > 0:
                time.sleep(sleep_dur)
            attempt += 1
            continue
        code = payload.get("code", 200)
        if code != 200:
            msg = payload.get("msg", "KeyAI status error")
            if code == 401:
                raise KeyAIAuthError(msg)
            logger.warning("KeyAI status error task_id=%s code=%s msg=%s", task_id, code, msg)
            sleep_dur = _keyai_poll_sleep(attempt, delay)
            if deadline is not None:
                sleep_dur = min(sleep_dur, max(deadline - time.time(), 0))
            if sleep_dur > 0:
                time.sleep(sleep_dur)
            attempt += 1
            continue
        data = payload.get("data") or {}
        status = data.get("successFlag")
        details = data.get("response") or {}
        image_url = details.get("resultImageUrl") or details.get("originImageUrl")
        error_message = data.get("errorMessage") or details.get("errorMessage") or payload.get("msg")
        if status != last_status or error_message != last_error_message:
            _ai_log_info(
                "KeyAI poll task_id=%s attempt=%s status=%s has_image=%s error=%s remaining=%.1fs",
                task_id,
                attempt + 1,
                status,
                bool(image_url),
                error_message or "",
                (deadline - time.time()) if deadline else -1,
            )
            last_status = status
            last_error_message = error_message
        if status == 1 and image_url:
            return _keyai_fetch_image(image_url), None
        if status not in (None, 0, 2):
            logger.warning(
                "KeyAI task ended without image task_id=%s status=%s error=%s",
                task_id,
                status,
                error_message,
            )
            _ai_log_info(
                "KeyAI poll terminal task_id=%s status=%s error=%s",
                task_id,
                status,
                error_message or "",
            )
            # Sanitize: keep raw detail in logs above, return clean reason
            clean_reason = "KeyAI task failed"
            if error_message:
                em = str(error_message).lower()
                if "not found" in em:
                    clean_reason = "KeyAI task not found"
                elif "safety" in em or "blocked" in em or "moderation" in em:
                    clean_reason = "KeyAI image blocked by content policy"
                else:
                    clean_reason = "KeyAI generation error"
            return None, clean_reason
        sleep_dur = _keyai_poll_sleep(attempt, delay)
        if deadline is not None:
            sleep_dur = min(sleep_dur, max(deadline - time.time(), 0))
        if sleep_dur > 0:
            time.sleep(sleep_dur)
        attempt += 1
    logger.warning("KeyAI task timed out task_id=%s attempts=%s", task_id, attempt)
    _ai_log_info(
        "KeyAI poll timeout task_id=%s attempts=%s last_status=%s last_error=%s",
        task_id,
        attempt,
        last_status,
        last_error_message or "",
    )
    return None, "KeyAI task timed out"



def _keyai_generate_flux(
    prompt: str,
    aspect_ratio: str,
    input_image: Optional[str],
    *,
    model: str,
    deadline: float | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    if not model:
        logger.warning("KeyAI image model not configured")
        return None, "KeyAI model not configured"
    _ai_log_info(
        "KeyAI generation start provider=flux model=%s aspect_ratio=%s has_input=%s",
        model,
        aspect_ratio,
        bool(input_image),
    )
    _ai_log_snippet("keyai_flux_prompt", prompt, max_len=220)
    payload = {
        "prompt": prompt,
        "enableTranslation": True,
        "aspectRatio": aspect_ratio,
        "outputFormat": "png",
        "promptUpsampling": False,
        "model": model,
    }
    if input_image:
        payload["inputImage"] = input_image
    try:
        response = httpx.post(
            f"{KEYAI_API_BASE}/api/v1/flux/kontext/generate",
            headers=_keyai_headers(),
            json=payload,
            timeout=60,
        )
        response.raise_for_status()
        body = response.json()
    except Exception as exc:
        logger.warning("KeyAI generation call failed: %s", exc)
        return None, f"KeyAI generation request failed: {exc}"
    code = body.get("code", 200)
    if code != 200:
        msg = body.get("msg", "KeyAI generation error")
        if code == 401:
            raise KeyAIAuthError(msg)
        logger.warning("KeyAI generation error code=%s msg=%s payload=%s", code, msg, body)
        return None, msg
    task_id = ((body or {}).get("data") or {}).get("taskId")
    if not task_id:
        logger.warning("KeyAI generation response missing taskId payload=%s", body)
        return None, "KeyAI did not provide a task id"
    _ai_log_info("KeyAI generation task created provider=flux model=%s task_id=%s", model, task_id)
    return _keyai_poll_result(task_id, deadline=deadline)

# ── fal.ai provider ──────────────────────────────────────────────────

def _generate_falai_body_render(
    prompt: str,
    reference_photo: bytes | None,
    reference_mime: str | None,
    *,
    deadline: float | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Generate a body render via fal.ai (Flux Kontext Pro or similar).

    Flow:
      1. Prepare + base64-encode the reference photo (reuse KeyAI prep)
      2. POST to queue.fal.run to submit the job → get request_id + status/response URLs
      3. Poll status_url until COMPLETED or deadline
      4. GET response_url → extract image URL → download → base64
    """
    endpoint = _falai_model_endpoint()
    if not endpoint:
        return None, "fal.ai model not configured"
    headers = _falai_headers()
    _ai_log_info(
        "fal.ai body render start endpoint=%s has_reference=%s",
        endpoint,
        bool(reference_photo),
    )
    _ai_log_snippet("falai_prompt", prompt, max_len=220)

    # Prepare reference image as base64 data URI
    image_url = None
    if reference_photo:
        prepped_bytes, prepped_mime = _prepare_keyai_upload_image(reference_photo, reference_mime)
        try:
            encoded = base64.b64encode(prepped_bytes).decode("ascii")
        except Exception:
            logger.exception("fal.ai base64 encoding failed")
            return None, "fal.ai image encoding failed"
        image_url = f"data:{prepped_mime};base64,{encoded}"
        _ai_log_info("fal.ai reference prepared bytes=%s mime=%s", len(prepped_bytes), prepped_mime)

    # Build payload — Flux 2 Pro/Max Edit uses `image_urls` (array) with @N
    # prompt references; Kontext uses `image_url` (single string).
    is_flux2_edit = "flux-2" in (FALAI_IMAGE_EDIT_MODEL or "")
    payload: dict[str, Any] = {
        "prompt": f"@1 {prompt}" if (is_flux2_edit and image_url) else prompt,
        "output_format": "png",
        # 3:4 portrait at Instagram-grade resolution for social sharing.
        # Kontext Pro may ignore this but it doesn't hurt to send it.
        "image_size": {"width": 768, "height": 1024},
    }
    if image_url:
        if is_flux2_edit:
            payload["image_urls"] = [image_url]
        else:
            payload["image_url"] = image_url

    # Step 1: Submit to queue
    submit_url = f"{FALAI_API_BASE}/{endpoint}"
    try:
        resp = httpx.post(submit_url, headers=headers, json=payload, timeout=httpx.Timeout(30, connect=5.0, read=15.0))
        resp.raise_for_status()
        queue_data = resp.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code if exc.response else "n/a"
        if status == 401:
            logger.error("fal.ai authentication failed")
            return None, "fal.ai authentication failed"
        logger.warning("fal.ai submit failed status=%s error=%s", status, exc)
        return None, f"fal.ai submit failed: {exc}"
    except Exception as exc:
        logger.warning("fal.ai submit failed: %s", exc)
        return None, f"fal.ai submit failed: {exc}"

    request_id = queue_data.get("request_id")
    status_url = queue_data.get("status_url")
    response_url = queue_data.get("response_url")
    if not request_id or not response_url:
        logger.warning("fal.ai submit missing request_id or response_url payload=%s", queue_data)
        return None, "fal.ai did not return a request id"
    _ai_log_info("fal.ai job submitted request_id=%s", request_id)

    # Step 2: Poll for completion
    poll_url = status_url or f"{FALAI_API_BASE}/{endpoint}/requests/{request_id}/status"
    result_url = response_url or f"{FALAI_API_BASE}/{endpoint}/requests/{request_id}"
    poll_deadline = deadline or (time.time() + 60)
    attempt = 0
    while time.time() < poll_deadline:
        remaining = poll_deadline - time.time()
        if remaining <= 0:
            break
        sleep_dur = min(1.5 if attempt < 5 else 3.0, remaining)
        if sleep_dur > 0:
            time.sleep(sleep_dur)
        attempt += 1
        try:
            req_budget = min(15.0, max(remaining, 2.0))
            # Explicit connect + read timeouts prevent fal.ai slow-drip stalls
            # where the TCP connection is open but data trickles just enough
            # to defeat a simple total-request timeout.
            req_timeout = httpx.Timeout(req_budget, connect=5.0, read=10.0)
            status_resp = httpx.get(poll_url, headers=headers, timeout=req_timeout)
            status_resp.raise_for_status()
            status_data = status_resp.json()
        except Exception as exc:
            _ai_log_info("fal.ai status poll failed attempt=%s error=%s", attempt, exc)
            continue

        status = status_data.get("status", "").upper()
        _ai_log_info(
            "fal.ai poll attempt=%s status=%s remaining=%.1fs",
            attempt, status, poll_deadline - time.time(),
        )
        if status == "COMPLETED":
            break
        if status in ("FAILED", "CANCELLED"):
            error_msg = status_data.get("error", "fal.ai generation failed")
            logger.warning("fal.ai job failed request_id=%s status=%s error=%s", request_id, status, error_msg)
            return None, f"fal.ai generation failed: {error_msg}"
    else:
        # while-else: loop ended without break (deadline reached)
        logger.warning("fal.ai job timed out request_id=%s attempts=%s", request_id, attempt)
        return None, "fal.ai task timed out"

    # Step 3: Fetch result
    try:
        result_resp = httpx.get(result_url, headers=headers, timeout=httpx.Timeout(30, connect=5.0, read=15.0))
        result_resp.raise_for_status()
        result_data = result_resp.json()
    except Exception as exc:
        logger.warning("fal.ai result fetch failed request_id=%s error=%s", request_id, exc)
        return None, f"fal.ai result fetch failed: {exc}"

    images = result_data.get("images") or []
    if not images:
        logger.warning("fal.ai result has no images request_id=%s payload=%s", request_id, result_data)
        return None, "fal.ai returned no images"
    img_entry = images[0]
    img_w = img_entry.get("width", "?")
    img_h = img_entry.get("height", "?")
    _ai_log_info("fal.ai output image dimensions=%sx%s", img_w, img_h)
    image_download_url = img_entry.get("url")
    if not image_download_url:
        logger.warning("fal.ai image entry has no url request_id=%s", request_id)
        return None, "fal.ai image missing URL"

    # Step 4: Download and base64-encode
    try:
        img_resp = httpx.get(image_download_url, timeout=httpx.Timeout(30, connect=5.0, read=15.0))
        img_resp.raise_for_status()
        b64_image = base64.b64encode(img_resp.content).decode("ascii")
    except Exception as exc:
        logger.warning("fal.ai image download failed url=%s error=%s", image_download_url, exc)
        return None, f"fal.ai image download failed: {exc}"

    elapsed = round(time.time() - (poll_deadline - 60 if not deadline else deadline - 95), 1)
    _ai_log_info("fal.ai render success request_id=%s attempts=%s", request_id, attempt)
    return b64_image, None


def _generate_keyai_body_render(
    prompt: str,
    reference_photo: bytes | None,
    reference_mime: str | None,
    *,
    deadline: float | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    configs = _keyai_model_configs()
    if not configs:
        return None, "KeyAI model not configured"
    _ai_log_info(
        "KeyAI body render start configs=%s has_reference=%s reference_mime=%s",
        configs,
        bool(reference_photo),
        reference_mime or "",
    )
    input_image = None
    if reference_photo:
        input_image = _keyai_upload_reference(reference_photo, reference_mime)
        if not input_image:
            return None, "KeyAI reference upload failed"
    last_error: Optional[str] = None
    for provider, model in configs:
        render, error = _keyai_generate_flux(
            prompt,
            aspect_ratio="3:4",
            input_image=input_image,
            model=model,
            deadline=deadline,
        )
        if render:
            _ai_log_info("KeyAI render success provider=%s model=%s", provider, model)
            return render, None
        last_error = error or f"{provider} render unavailable"
        logger.warning(
            "KeyAI provider failed provider=%s model=%s error=%s",
            provider,
            model,
            last_error,
        )
    return None, last_error

def generate_body_render(
    goal: str,
    level: str,
    weeks: int,
    reference_photo: bytes | None = None,
    reference_mime: str | None = None,
    gender: str | None = None,
    only_provider: str | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    goal_desc = goal or "recomp"
    context_bits: List[str] = []
    gender_normalized = (gender or "").strip().lower()
    if gender_normalized == "female":
        context_bits.append("identifies as female and wants a beautiful, lean, sculpted, elevated look with noticeably refined facial features")
    elif gender_normalized == "male":
        context_bits.append("identifies as male and wants a handsome, calm, upgraded look")
    elif gender_normalized == "nonbinary":
        context_bits.append("identifies as non-binary and wants an androgynous presentation")
    # Gender-aware goal visuals — men default toward muscular/handsome, women toward lean/beautiful
    if gender_normalized == "female":
        goal_visual = {
            "cut": "a slim, toned feminine figure with a defined waist, lean arms, visible waist-to-hip definition, and luminous skin — editorial-model striking, the kind of effortlessly beautiful transformation people screenshot and share. Face: refined contoured jawline, sculpted high cheekbones, slightly slimmer face shape, fuller lashes, luminous dewy skin, bright captivating eyes — top-model beautiful while still clearly the same person",
            "recomp": "a lean, sculpted feminine physique with toned arms, a cinched waist, defined hourglass proportions, and luminous skin — fashion-model lean with a healthy athletic glow, the kind of stunning transformation people screenshot and share. Face: refined contoured jawline, sculpted high cheekbones, slightly slimmer face shape, fuller lashes, luminous glowing complexion, bright confident eyes — top-model beautiful while still clearly the same person",
            "bulk": "a strong, athletic feminine build with defined shoulders, toned legs, a sculpted waist, and a powerful yet graceful hourglass frame — fitness-cover stunning, the kind of powerful beauty that people screenshot and share. Face: refined contoured jawline, sculpted high cheekbones, radiant glowing skin, fuller lashes, bright captivating eyes, strong confident expression — top-model beautiful while still clearly the same person",
        }.get(goal_desc, "a healthier, stunningly more beautiful feminine physique with a refined jawline, sculpted cheekbones, glowing skin, bright eyes, and an obvious wow-factor transformation")
    elif gender_normalized == "male":
        goal_visual = {
            "cut": "a lean, defined masculine physique with visible muscle tone, a trim waist, and a V-shaped torso — athletic-model tier, like a leading man at peak fitness, the kind of transformation people screenshot and share. Face: chiseled jawline, defined cheekbones, clearer glowing skin, calm confident eyes — top-model handsome while still clearly the same person",
            "recomp": "a muscular, athletic masculine build with a filled-out chest, defined arms, strong shoulders, and a V-shaped torso — leading-man physique, athletic model tier, the kind of transformation people screenshot and share. Face: chiseled jawline, defined cheekbones, clearer glowing skin, calm composed expression, bright confident eyes — top-model handsome while still clearly the same person",
            "bulk": "a powerful, muscular masculine frame with a broad chest, strong arms, wide shoulders, and an imposing athletic presence — elite-level physique that commands a room, the kind of transformation people screenshot and share. Face: chiseled jawline, strong defined cheekbones, healthy glowing skin, calm composed eyes — top-model handsome while still clearly the same person",
        }.get(goal_desc, "a healthier, dramatically more handsome masculine physique with a sharper jaw, glowing skin, athletic muscle, and an obvious wow-factor transformation")
    else:
        # Gender unknown or nonbinary — stay conservative, just elevate attractiveness as-is
        goal_visual = {
            "cut": "a leaner, more defined physique with improved tone, a trimmer waist, clean proportions, and luminous skin — strikingly more attractive, the kind of glow-up people screenshot and share. Face: clearer glowing complexion, brighter eyes, refined features, the kind of face that stops you mid-scroll",
            "recomp": "a fitter, athletic physique with better proportions, improved posture, visible tone, and luminous skin — strikingly more attractive, the kind of transformation people screenshot and share. Face: clearer skin, brighter eyes, more defined features, the kind of face that stops you mid-scroll",
            "bulk": "a stronger, more powerful physique with fuller muscles, broader frame, athletic presence, and healthy glowing skin — obviously more striking and confident, the kind of transformation people screenshot and share. Face: clearer complexion, brighter eyes, a self-assured expression, the kind of face that stops you mid-scroll",
        }.get(goal_desc, "a healthier, fitter, and strikingly more attractive physique with glowing skin, bright eyes, and an obvious wow-factor transformation")

    # Scale transformation intensity to timeline — short timelines get subtle changes
    if weeks <= 6:
        intensity = "subtle but noticeable — slightly improved tone, better skin, improved posture. Do NOT show dramatic muscle gain or major body recomposition; keep changes realistic for the short timeframe"
    elif weeks <= 16:
        intensity = "moderate and believable — visible improvement in fitness, definition, and confidence, but still clearly the same person at a similar body composition"
    else:
        intensity = "dramatic and aspirational — a striking transformation that makes the person look like a significantly upgraded version of themselves, the kind of before/after that goes viral"

    # Flux 2 Pro Edit is an editing model — framing as "transform this person"
    # yields better identity preservation than "create an image of a person".
    # Kontext / KeyAI are generation models, so "Create" phrasing works fine.
    _is_edit_model = "flux-2" in (FALAI_IMAGE_EDIT_MODEL or "")
    _open = (
        f"Transform this person to show a realistic, aspirational {weeks}-week fitness transformation result. "
        if _is_edit_model
        else f"Create a realistic, aspirational image of a person after a {weeks}-week fitness transformation. "
    )
    base_prompt = (
        f"{_open}"
        f"Transformation intensity: {intensity}. "
        "THE #1 PRIORITY: a noticeably MORE ATTRACTIVE version of the person in the reference photo — better-looking, healthier, more confident. "
        f"Fitness direction: {goal_visual}. Attractiveness always comes first — the goal only flavors the body shape. "
        "Flattering warm lighting with a subtle glow. Improved posture, healthier vibrant skin, confident attractive appearance. "
        "IDENTITY: Same person, dramatically better — like their most flattering photo ever vs a passport photo. "
        "Same general face, skin tone, hair color — but you may enhance and refine: sharpen and contour the jawline, slim the face slightly, clear up skin, brighten eyes, improve hair, enhance lashes. "
        "They should think 'that's me, but I look incredible.' Keep clothing vibe consistent. Do not change gender. "
        "If feminine: refined contoured jawline, sculpted cheekbones, slightly slimmer face, fuller lashes, luminous dewy skin, bright captivating eyes, editorial-model stunning. Clothing should flatter a toned figure — a fitted silhouette that shows a defined waist and sculpted frame. "
        "If masculine: sharper jawline, clearer glowing skin, calm confident eyes, athletic-model muscle tone, leading-man presence. Clothing should fit a more muscular frame — broader shoulders, visible traps, a shirt that shows the build underneath. "
        "The result should be the kind of transformation photo people screenshot and share."
    )
    if context_bits:
        base_prompt += " The client " + " and ".join(context_bits) + "."
    prompt = base_prompt

    # ------------------------------------------------------------------
    # OpenAI-safe prompt: uses a separate openai_goal_visual that
    # describes the same transformation as fitness outcomes without
    # body-part + attractiveness combos that trigger safety_violations.
    # The full goal_visual (with "chiseled jawline", "filled-out chest"
    # etc.) triggers [sexual] when paired with a reference photo via
    # images.edit, even on an innocent headshot in a shirt.
    # ------------------------------------------------------------------
    if gender_normalized == "female":
        openai_goal_visual = {
            "cut": "a slim, toned figure with a defined waist, elegant proportions, and a healthy glow — editorial-model striking, the kind of effortlessly beautiful transformation people screenshot and share",
            "recomp": "a lean, sculpted figure with a cinched waist, graceful hourglass proportions, and a healthy athletic glow — fashion-model fit, the kind of stunning transformation people screenshot and share",
            "bulk": "a strong, athletic figure with sculpted proportions, a powerful yet graceful presence — fitness-cover worthy, the kind of transformation people screenshot and share",
        }.get(goal_desc, "a healthier, fitter physique with refined proportions and a radiant glow — strikingly more attractive")
    elif gender_normalized == "male":
        openai_goal_visual = {
            "cut": "a lean, defined athletic build with visible tone and a commanding frame — leading-man physique, the kind of transformation people screenshot and share",
            "recomp": "a muscular, athletic build with a commanding frame, strong posture, and visible power — leading-man physique, athletic-model tier, the kind of transformation people screenshot and share",
            "bulk": "a powerful, imposing athletic build with a commanding frame and unmistakable strength — elite-level physique that commands a room, the kind of transformation people screenshot and share",
        }.get(goal_desc, "a healthier, fitter physique with athletic presence — strikingly more attractive")
    else:
        openai_goal_visual = {
            "cut": "a leaner, more defined physique with improved tone and a healthy glow — strikingly more attractive, the kind of transformation people screenshot and share",
            "recomp": "a fitter, athletic physique with better proportions and a healthy glow — strikingly more attractive, the kind of transformation people screenshot and share",
            "bulk": "a stronger, more powerful physique with athletic presence and a healthy glow — strikingly more attractive, the kind of transformation people screenshot and share",
        }.get(goal_desc, "a healthier, fitter physique with a radiant glow — strikingly more attractive")

    openai_prompt = (
        f"Create a realistic, aspirational image of a person after a {weeks}-week fitness transformation. "
        f"Transformation intensity: {intensity}. "
        "THE #1 PRIORITY: a noticeably MORE ATTRACTIVE version of the person in the reference photo — better-looking, healthier, more confident. "
        f"Fitness direction: {openai_goal_visual}. Attractiveness always comes first — the goal only flavors the body shape. "
        "Face: sharper, more refined and contoured features with glowing healthy skin, bright captivating eyes, and a striking polished look — like a magazine-cover version of themselves while still clearly the same person. "
        "Flattering warm lighting with a subtle glow. Improved posture, healthier vibrant skin, confident attractive appearance. "
        "IDENTITY: Same person, dramatically better — like their most flattering photo ever vs a passport photo. "
        "Same general face, skin tone, hair color — but you may enhance and refine features. "
        "They should think 'that's me, but I look incredible.' Keep clothing vibe consistent. Do not change gender. "
        "If feminine: refined contoured face, sculpted cheekbones, luminous radiant skin, bright captivating eyes — editorial-model stunning. Clothing should flatter a toned, sculpted figure. "
        "If masculine: sharper more defined features, healthy glowing skin, calm confident presence, athletic-model build — leading-man striking. Clothing should suggest a more athletic frame. "
        "The result should be the kind of transformation photo people screenshot and share."
    )

    providers = _image_provider_sequence()
    _ai_log_info(
        "body render request goal=%s level=%s weeks=%s providers=%s with_reference=%s",
        goal,
        level,
        weeks,
        providers,
        bool(reference_photo),
    )
    if not providers:
        configured = _image_edit_provider() or "auto"
        _ai_log_info("No image edit providers configured (IMAGE_EDIT_PROVIDER=%s); returning text preview", configured)
        return None, None
    # If only_provider is set, filter to just that provider (used by client-side fallback).
    # "primary" is a meta-value: resolves to the first non-openai provider in the sequence.
    # "fallback" is a meta-value: KeyAI (full budget) then OpenAI (remaining).
    if only_provider:
        if only_provider == "primary":
            providers = [p for p in providers if p not in ("openai", "keyai")]
        elif only_provider == "fallback":
            providers = [p for p in providers if p in ("keyai", "openai")]
        else:
            providers = [p for p in providers if p == only_provider]
        _ai_log_info("provider filter active only_provider=%s providers=%s", only_provider, providers)
        if not providers:
            return None, f"Provider {only_provider} not configured"
    render_start = time.time()
    # 95 s server-side budget → leaves ~3 s margin inside the client's
    # 98 s abort and Cloudflare's 100 s proxy timeout.
    _RENDER_BUDGET_SECONDS = 95
    render_deadline = render_start + _RENDER_BUDGET_SECONDS
    primary_reason: Optional[str] = None
    openai_reason: Optional[str] = None
    openai_notice: Optional[str] = None
    keyai_deadline: Optional[float] = None  # set when KeyAI runs; OpenAI shares this budget
    for provider in providers:
        if provider == "falai":
            _FALAI_QUICK_FAIL_THRESHOLD = 45  # seconds — if first attempt fails faster than this, retry
            falai_deadline = time.time() + _RENDER_BUDGET_SECONDS  # single 95s budget for all fal.ai attempts
            for falai_attempt in range(1, 3):  # max 2 attempts
                attempt_start = time.time()
                attempt_deadline = falai_deadline  # retry gets whatever's left of the 95s
                try:
                    render, falai_error = _generate_falai_body_render(
                        prompt,
                        reference_photo,
                        reference_mime,
                        deadline=attempt_deadline,
                    )
                except Exception as exc:
                    logger.warning("fal.ai body render failed attempt=%s: %s", falai_attempt, exc)
                    render = None
                    falai_error = str(exc)
                if render:
                    _ai_log_info("fal.ai body render success goal=%s level=%s weeks=%s attempt=%s", goal, level, weeks, falai_attempt)
                    return render, None
                falai_elapsed = round(time.time() - attempt_start, 1)
                logger.warning(
                    "fal.ai body render unavailable goal=%s level=%s weeks=%s attempt=%s reason=%s elapsed=%.1fs",
                    goal, level, weeks, falai_attempt, falai_error, falai_elapsed,
                )
                # Only retry if the first attempt failed quickly (transient error).
                # If it used most of the budget (timeout), don't waste another 95s.
                if falai_attempt == 1 and falai_elapsed < _FALAI_QUICK_FAIL_THRESHOLD:
                    _ai_log_info("fal.ai quick fail (%.1fs < %ss), retrying with %.0fs remaining budget", falai_elapsed, _FALAI_QUICK_FAIL_THRESHOLD, falai_deadline - time.time())
                    continue
                break
            primary_reason = falai_error or "fal.ai render unavailable"
            _ai_log_info("fal.ai failed, falling through to next provider")
            continue
        if provider == "keyai":
            # KeyAI gets a full fresh budget (not the remainder of fal.ai's budget)
            keyai_start = time.time()
            keyai_deadline = keyai_start + _RENDER_BUDGET_SECONDS
            try:
                render, keyai_error = _generate_keyai_body_render(
                    prompt,
                    reference_photo,
                    reference_mime,
                    deadline=keyai_deadline,
                )
            except KeyAIAuthError as exc:
                logger.error("KeyAI authentication failed: %s", exc)
                return None, f"KeyAI authentication failed: {exc}"
            except Exception as exc:
                logger.warning("KeyAI body render failed: %s", exc)
                render = None
                keyai_error = str(exc)
            if render:
                _ai_log_info("KeyAI body render success goal=%s level=%s weeks=%s", goal, level, weeks)
                return render, None
            primary_reason = keyai_error or "KeyAI render unavailable"
            keyai_elapsed = round(time.time() - keyai_start, 1)
            logger.warning(
                "KeyAI body render unavailable goal=%s level=%s weeks=%s reason=%s elapsed=%.1fs",
                goal,
                level,
                weeks,
                primary_reason,
                keyai_elapsed,
            )
            _ai_log_info("KeyAI failed after %.1fs, falling through to next provider", keyai_elapsed)
            continue
        if provider == "openai":
            # OpenAI shares KeyAI's 95s budget — only run if time remains
            if keyai_deadline is not None and time.time() >= keyai_deadline:
                _ai_log_info("OpenAI skipped — no budget remaining from KeyAI's 95s window")
                continue
            _ai_log_info(
                "OpenAI body render attempt goal=%s level=%s weeks=%s reference=%s",
                goal,
                level,
                weeks,
                bool(reference_photo),
            )
            try:
                render, openai_notice = _generate_image(openai_prompt, reference_photo=reference_photo)
            except Exception as exc:
                logger.warning("OpenAI body render failed: %s", exc)
                render = None
                openai_reason = str(exc) or "OpenAI render failed"
                continue
            if render:
                if primary_reason and openai_notice:
                    _ai_log_info("OpenAI body render success via prompt-only fallback goal=%s level=%s weeks=%s", goal, level, weeks)
                    return render, f"{primary_reason}. {openai_notice}"
                if primary_reason:
                    _ai_log_info("OpenAI body render success goal=%s level=%s weeks=%s", goal, level, weeks)
                    return render, f"{primary_reason}. Showing OpenAI fallback preview."
                if openai_notice:
                    _ai_log_info("OpenAI body render success via prompt-only fallback goal=%s level=%s weeks=%s", goal, level, weeks)
                    return render, openai_notice
                _ai_log_info("OpenAI body render success goal=%s level=%s weeks=%s", goal, level, weeks)
                return render, None
            openai_reason = "OpenAI render unavailable"
            logger.warning(
                "OpenAI body render unavailable goal=%s level=%s weeks=%s",
                goal,
                level,
                weeks,
            )
    fallback_message = primary_reason
    if primary_reason and openai_reason:
        fallback_message = f"{primary_reason}. {openai_reason}."
    return None, fallback_message


def generate_mind_reset(desired_effect: str, total_time: str) -> dict:
    """Generate a cached, performance-oriented Mind Reset routine."""
    cache_key = mind_reset_cache_key(desired_effect, total_time)

    def _generate():
        return _generate_mind_reset_inner(desired_effect, total_time), True

    return _cached_brief(cache_key, _generate)


def _generate_mind_reset_inner(desired_effect: str, total_time: str) -> dict:
    """Generate a performance-oriented Mind Reset routine as structured JSON."""
    effect = (desired_effect or "CALM").strip().upper()
    if effect not in {"CALM", "FOCUSED", "ENERGIZED"}:
        effect = "CALM"
    time_label = "5 minutes" if str(total_time).strip().startswith("5") else "2 minutes"
    as_of = datetime.now(ET_ZONE).strftime("%Y-%m-%d %H:%M ET")
    collapsed_title = f"⚡ {time_label.split()[0]}-Minute Mind Reset"
    collapsed_subtitle = "Ease stress and reset your focus"
    if effect == "FOCUSED":
        collapsed_subtitle = "Restore clarity and steady attention"
    elif effect == "ENERGIZED":
        collapsed_subtitle = "Lift alertness and readiness"

    system = (
        "You create short Mind Reset routines that feel like a performance tool, not a meditation guide.\n\n"
        "This is NOT a wellness app. This is a quick reset before something important — "
        "a trade, a decision, a tough conversation, a focused work block.\n\n"
        "Audience:\n"
        "- Ambitious people who manage money, health, and busy lives\n"
        "- They respect their time — every second must feel purposeful\n"
        "- They want to feel sharper after, not just calmer\n\n"
        "Situational awareness — CRITICAL:\n"
        "- Subtly anchor the routine to a real-life moment\n"
        "- The user should feel: 'this is exactly the right moment to do this'\n"
        "- Think: before switching tasks, after long focus, before a decision, when energy drops\n"
        "- The routine should feel alive and timely, not pre-packaged\n\n"
        "Writing style — CRITICAL:\n"
        "- Short sentences. Direct. No filler.\n"
        "- BREVITY IS KING: each step instruction must be max 2 short sentences on mobile\n"
        "- Trim aggressively. If a micro-insight exceeds 8 words, cut it down.\n"
        "- Example: NOT 'Still eyes signal a stable environment, instantly quieting the brain threat-detection system.'\n"
        "  YES: 'Still eyes signal safety. Your brain quiets fast.'\n"
        "- Each step has TWO parts: the action + a micro-insight (why it matters)\n"
        "- Micro-insights must reveal something slightly non-obvious — connect body to thinking\n"
        "- They should feel like a realization, not a fact\n"
        "- Reward language: say 'this is where X shifts' not 'this helps X' — make it feel immediate\n"
        "- Kill wellness voice: no 'gently', 'notice', 'if it feels comfortable', 'allow yourself'\n"
        "- Replace with: grounded, direct, intentional language\n"
        "- Instructions should read like a coach who has done this 1000 times\n\n"
        "Anti-template rules — CRITICAL:\n"
        "- Vary the rhythm across steps. Not every step should have the same structure.\n"
        "- Some steps can be 1 sentence. Some can be 2-3.\n"
        "- Vary sentence length within steps — mix short punchy lines with slightly longer ones\n"
        "- The routine should feel human and slightly unpredictable, not generated\n\n"
        "Performance framing:\n"
        "- Subtly reinforce that this improves decisions, sharpens thinking, or clears noise\n"
        "- The user should feel like they gained an edge, not just relaxed\n"
        "- Occasionally reinforce identity: 'this is what consistent performers do', "
        "'people who do this stay sharp'\n\n"
        "Safety (non-negotiable):\n"
        "- Everything doable seated or standing\n"
        "- No medical or therapeutic claims\n"
        "- No spiritual language\n"
        "- No intense physical exertion\n\n"
        "Adapt based on desired_effect:\n"
        "- CALM → slow the nervous system, release physical tension, quiet mental noise\n"
        "- FOCUSED → cut distractions, sharpen attention, prepare for deep work\n"
        "- ENERGIZED → increase alertness, activate the body, build momentum\n\n"
        "QUALITY REFERENCE — match this level:\n\n"
        "Step: Settle In (30s)\n"
        "Sit upright, feet grounded. Your body slows first — your mind follows.\n\n"
        "Step: Breathing (45s)\n"
        "In through your nose. Out slower than you came in. "
        "This is where your nervous system shifts gears.\n\n"
        "Step: Release (45s)\n"
        "Lift your shoulders slightly — then drop them. "
        "That tension you just let go? It was clouding your next decision.\n\n"
        "Optional: Reset (30s)\n"
        "Hold your gaze steady or close your eyes. "
        "Give your mind a moment to catch up to your body.\n\n"
        "Notice: action is short and direct, micro-insight reveals something non-obvious about WHY it matters. "
        "Every step should make the user think 'oh — that makes sense.' Match this quality exactly."
    )
    user = (
        "Create a Mind Reset routine.\n\n"
        "Context:\n"
        f"- desired_effect: {effect}\n"
        f"- total_time: {time_label}\n"
        "- environment: desk, chair, or standing\n\n"
        "Requirements:\n"
        "1) 3-4 steps. Each step: short action + one micro-insight that reveals something non-obvious.\n"
        "2) ONE optional step at the end.\n"
        "3) A closing payoff line — one sentence that makes the user feel they just gained an edge.\n"
        "4) Short sentences. No filler. Direct tone.\n"
        "5) Each instruction should be 2-3 short sentences max.\n"
        "6) Vary rhythm — not every step should have the same structure or length.\n"
        "7) Vary the routine each time — do not copy the quality reference examples verbatim.\n\n"
        "Payoff line examples (vary the tone — sometimes confident, sometimes provocative, sometimes quiet):\n"
        '- "You just gave your brain a 2-minute edge. Most people won\'t."\n'
        '- "Your next decision just got clearer."\n'
        '- "Most people skip this. That\'s why they stay foggy."\n'
        '- "That 2 minutes just changed your next hour."\n'
        '- "You just reset faster than most people realize is possible."\n'
        '- "This is what consistent performers do between moves."\n\n'
        "Return valid JSON ONLY in this exact format:\n\n"
        "{\n"
        '  "as_of": "YYYY-MM-DD HH:MM ET",\n'
        '  "collapsed": {\n'
        '    "title": "",\n'
        '    "subtitle": ""\n'
        "  },\n"
        '  "expanded": {\n'
        '    "title": "",\n'
        '    "total_time": "",\n'
        '    "steps": [\n'
        "      {\n"
        '        "step": 1,\n'
        '        "title": "",\n'
        '        "time": "",\n'
        '        "instruction": ""\n'
        "      }\n"
        "    ],\n"
        '    "optional_step": {\n'
        '      "title": "",\n'
        '      "time": "",\n'
        '      "instruction": ""\n'
        "    },\n"
        '    "payoff": ""\n'
        "  }\n"
        "}"
    )

    raw = health_complete(system, user, source="health_mind_reset")
    parsed = _extract_structured_json_block(_clean_json_text(raw))
    if isinstance(parsed, dict):
        parsed.setdefault("as_of", as_of)
        parsed.setdefault("collapsed", {"title": collapsed_title, "subtitle": collapsed_subtitle})
        parsed.setdefault(
            "expanded",
            {
                "title": "Mind Reset",
                "total_time": time_label,
                "steps": [],
                "optional_step": {"title": "", "time": "", "instruction": ""},
            },
        )
        return parsed
    return {
        "as_of": as_of,
        "collapsed": {"title": collapsed_title, "subtitle": collapsed_subtitle},
        "expanded": {
            "title": "Mind Reset",
            "total_time": time_label,
            "steps": [
                {"step": 1, "title": "Settle In", "time": "30s", "instruction": "Sit upright, feet grounded. Your body slows first — your mind follows."},
                {"step": 2, "title": "Breathing", "time": "60s", "instruction": "In through your nose. Out slower than you came in. This is where your nervous system shifts gears."},
                {"step": 3, "title": "Release", "time": "30s", "instruction": "Lift your shoulders slightly — then drop them. That tension you just let go? It was clouding your next decision."},
            ],
            "optional_step": {"title": "Reset", "time": "30s", "instruction": "Hold your gaze steady or close your eyes. Give your mind a moment to catch up to your body."},
            "payoff": "Most people skip this. That's why they stay foggy.",
        },
    }
