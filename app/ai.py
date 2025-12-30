"""Agentic AI helpers for wealth + health intelligence."""

from __future__ import annotations
import os
import json
import re
import ast
import base64
import uuid
from typing import Optional
import logging
import time
from datetime import datetime
from io import BytesIO
from typing import Any, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
from PIL import Image
from openai import OpenAI

from app.llm import router
from app.llm.providers import ProviderError

logger = logging.getLogger("upliftpal.ai")

KEYAI_API_BASE = os.getenv("KEYAI_API_BASE", "https://api.kie.ai")
KEYAI_UPLOAD_ENDPOINT = os.getenv("KEYAI_UPLOAD_ENDPOINT", "https://kieai.redpandaai.co/api/file-base64-upload")
KEYAI_IMAGE_EDIT_MODEL = os.getenv("KEYAI_IMAGE_EDIT_MODEL", "")
KEYAI_IMAGE_PROVIDER = (os.getenv("KEYAI_IMAGE_PROVIDER") or "").strip().lower()
PERPLEXITY_API_URL = os.getenv("PERPLEXITY_API_URL", "https://api.perplexity.ai/chat/completions")
ET_ZONE = ZoneInfo("America/New_York")
FINANCIAL_MARKET_RULES = (
    "Financial market / data rules:\n"
    "- When the user asks for ANY ticker (e.g., \"NVDA\"), price, level, volume, after-hours move, trade context, "
    "or market status, you MUST retrieve the freshest real-time data or closest to real-time as of today.\n"
    "- Include extended-hours data (pre-market or after-hours) when outside regular trading hours.\n"
    "- Always state the timestamp. If the member's timezone is known, state the timestamp in that timezone; "
    "otherwise use US/Eastern (EST).\n"
    "- Focus on major U.S. equities/ETFs unless user specifies otherwise."
)

# Wealth Page V2 - Desk-Specific AI Configuration
# Optimized for user experience (attract individuals) + cost efficiency
DESK_CONFIGS = {
    "options": {
        "temperature": 0.2,          # Precision for 0DTE execution
        "max_tokens": 650,            # ~200 tokens/ticker for 3 tickers
        "frequency_penalty": 0.1,     # Reduce repetitive language
        "ticker_count": 3,            # Default 3, max 6 (spec allows 3-6)
        "cache_ttl": 300,             # 5 min (upper bound of 1-5 min spec)
    },
    "swing": {
        "temperature": 0.3,           # Balanced structure + variety
        "max_tokens": 900,            # ~180 tokens/ticker for 5 tickers
        "frequency_penalty": 0.1,     # Keep rationales fresh
        "ticker_count": 5,            # Manageable for multi-day holds
        "cache_ttl": 1800,            # 30 min (moderate refresh)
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
    value = os.getenv("AI_LOGGING_ENABLED", "").strip().lower()
    return value in {"1", "true", "yes", "on"}

def _ai_log_info(message: str, *args) -> None:
    if _ai_logging_enabled():
        logger.info(message, *args)

def _new_request_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"

def _watchlist_cache_ttl(mode: str) -> int:
    if mode == "options":
        return _env_int("OPTIONS_DESK_CACHE", DESK_CONFIGS["options"]["cache_ttl"])
    if mode == "long":
        return _env_int("INVESTMENT_DESK_CACHE", DESK_CONFIGS["long"]["cache_ttl"])
    return _env_int("SWING_DESK_CACHE", DESK_CONFIGS["swing"]["cache_ttl"])

def watchlist_cache_ttl(mode: str) -> int:
    return _watchlist_cache_ttl(mode)

def _options_cache_ttl_default() -> int:
    return _env_int("OPTIONS_DESK_CACHE", DESK_CONFIGS["options"]["cache_ttl"])

def _levels_cache_ttl_default() -> int:
    return _env_int("OPTIONS_DESK_CACHE", DESK_CONFIGS["options"]["cache_ttl"])

_BRIEF_TTL_DEFAULT = 1800  # 30 minutes

def _brief_cache_ttl(key: str) -> int:
    base = (key or "").split(":", 1)[0]
    if base == "wealth_brief":
        return _env_int("DASHBOARD_WEALTH_CARD_CACHE", _BRIEF_TTL_DEFAULT)
    if base == "health_brief":
        return _env_int("DASHBOARD_HEALTH_CARD_CACHE", _BRIEF_TTL_DEFAULT)
    return _BRIEF_TTL_DEFAULT

def _normalize_ticker_key(tickers: str) -> str:
    cleaned = ",".join([t.strip().upper() for t in (tickers or "").split(",") if t.strip()])
    return cleaned or "default"

def wealth_brief_cache_key(wealth_profile: str, tickers: str) -> str:
    profile_key = (wealth_profile or "foundation").strip().lower() or "foundation"
    return f"wealth_brief:{profile_key}:{_normalize_ticker_key(tickers)}"

def health_brief_cache_key(health_goal: str, fitness_level: str) -> str:
    goal_key = (health_goal or "recomp").strip().lower() or "recomp"
    level_key = (fitness_level or "intermediate").strip().lower() or "intermediate"
    return f"health_brief:{goal_key}:{level_key}"

def cached_brief_timestamp(key: str) -> Optional[float]:
    cached = _BRIEF_CACHE.get(key)
    if not cached:
        return None
    ttl = _brief_cache_ttl(key)
    if ttl <= 0:
        return None
    cached_at, _ = cached
    if (time.time() - cached_at) >= ttl:
        _BRIEF_CACHE.pop(key, None)
        return None
    return cached_at

def _perplexity_market_context(source: str | None = None, request_id: str | None = None) -> dict:
    if _dashboard_wealth_provider() not in {"perplexity", "sonar"}:
        _ai_log_info("perplexity market context skipped; dashboard wealth provider not perplexity")
        return {}
    configured_model = _perplexity_default_model()
    as_of = datetime.now(ET_ZONE)
    schema = '{"pulse":"Two-sentence, high-impact intraday summary.","topLong":["TICKER: catalyst"],"topShort":["TICKER: catalyst"]}'
    system_prompt = (
        "You are a real-time U.S. equities desk analyst producing intraday market color for active traders. "
        "Blend verified live headlines, macro prints, sector/ETF flows, and S&P 500 / Nasdaq leadership. "
        "Prioritize what matters right now—pre-market, open, mid-session rotations, or close-drive flows depending on the timestamp. "
        "Tone = professional desk commentary, no filler, no clichés, no bracketed citations; use natural attributions only."
    )
    user_prompt = (
        f"Today is {as_of.strftime('%A, %B %d, %Y at %I:%M %p ET').lstrip('0')}. "
        f"Return JSON exactly matching {schema}. "
        "pulse = two sentences (<=70 words) covering index direction + catalyst. "
        "Emphasize rate expectations, big tech flow, sector laggards/leaders, and risk-on/off tone. "
        "Avoid predictions; focus on what's moving and why. "
        "topLong/topShort = top 3 tickers formatted as 'TICKER: ≤18-word catalyst'."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    raw = _perplexity_chat(messages, model=configured_model, source=source, request_id=request_id)
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("perplexity market context returned non-JSON: %s", exc)
        return _normalize_market_pulse(text)
    if not isinstance(data, dict):
        raise ValueError("Perplexity market context must return a JSON object")
    return _normalize_market_pulse(data)

def _rewrite_market_brief(raw_note: str) -> str:
    cleaned = (raw_note or "").strip()
    if not cleaned:
        return cleaned
    system_prompt = (
        "You are the editorial voice of UpliftPal, translating desk-level intel into friendly English. "
        "Keep it confident, hype but responsible, and limit to two sentences max."
    )
    user_prompt = (
        "Rewrite the market update below so it is beginner-friendly, two sentences max, "
        "explains what moved S&P/Nasdaq today, and ends with a specific opportunity or risk takeaway that names the sectors or tickers involved—avoid generic phrases like 'tech stocks' or 'everyday traders'. \n\n"
        f"Source update:\n{cleaned}"
    )
    rewritten = complete(system_prompt, user_prompt, temperature=0.35)
    return (rewritten or "").strip()

def _fallback_market_brief() -> dict:
    system = (
        "You are a real-time U.S. equities desk analyst generating a concise intraday market pulse. "
        "Only discuss developments tied to current U.S. market action, index movement, sector rotation, or widely reported headlines. "
        "Avoid speculative commentary."
    )
    user = (
        'Return JSON exactly matching {"pulse":"Two-sentence, high-impact intraday summary.","topLong":["Ticker 1","Ticker 2","Ticker 3"],"topShort":["Ticker 1","Ticker 2","Ticker 3"]}. '
        "Pulse = two sentences max, no predictions or clichés. "
        "Highlight SPX/NDX tone, sector leadership, ETF flows, mega-cap behavior, and macro prints only if relevant today. "
        "topLong/topShort = tickers best positioned for longs/shorts now with <=18-word catalysts."
    )
    try:
        raw = complete(system, user, temperature=0.35)
    except Exception as exc:
        logger.warning("market fallback prompt failed: %s", exc)
        return _normalize_market_pulse({"pulse": f"[AI delay] {exc}", "topLong": [], "topShort": []})
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("market fallback JSON parse failed: %s", exc)
        data = {"pulse": raw, "topLong": [], "topShort": []}
    return _normalize_market_pulse(data)


def _fallback_health_brief() -> dict:
    system = (
        "You are a joyful high-performance coach for Gen Z and millennials. "
        "In 1-2 sentences, highlight ONE buzzy wellness micro-habit and give ONE tiny action they can try today."
    )
    user = (
        "Share a concise, plain-English wellness tip that feels current on social media, sounds optimistic, and motivates someone juggling trading, training, and work."
    )
    try:
        summary = complete(system, user, temperature=0.6)
    except Exception as exc:
        summary = f"[AI delay] {exc}"
    return _normalize_health_brief(
        {
            "tip": summary,
            "extra": "Add one playful micro-mobility break or breathwork loop whenever you check the markets.",
            "stat": "+12% mood lift reported after five gratitude breaths (Harvard Health).",
            "routine": ["Inhale for 4", "Hold for 4", "Exhale for 6"],
        }
    )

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

#Kris added this for A+ 0DTE setups and Pump/Dump tags
def generate_zero_dte_setups(tickers: List[str]) -> str:
    """
    Generate A+ 0DTE setups and Pump/Dump tags for a small list of tickers.

    Returns a JSON array (string) of objects:
    {
      "ticker": "SPY",
      "bias": "bullish" | "bearish" | "neutral",
      "a_plus_call": "text",
      "a_plus_put": "text",
      "pump_or_dump": "PUMP" | "DUMP" | "MIXED",
      "reason": "short explanation"
    }
    """
    focus = ", ".join(t.upper() for t in tickers)
    system = (
        "You are an expert 0DTE options scalper on a professional desk. "
        "You MUST strictly follow the user's criteria for A+ setups and Pump vs Dump classification. "
        "Respond ONLY with a JSON array (no code fences, no commentary). "
        "Use straight double quotes and valid JSON."
    )

    # Condensed version of the rules Kris documented for quick reference.
    rules = """
A+ CALL SETUP (0DTE)
Recommend A+ buy calls at a micro pullback when:
- Red pullback candle volume is low.
- No long topping wicks.
- Price is above 9 EMA.
- MACD is positive and MACD line just crossed above signal line on 1-min, above zero line.
- No large 100k+ sell orders on L2 below current price.
- Retracement is not more than 50% of the prior move (preferably around 38.2% / 0.3 fib).
- Price action is in a clean uptrend, not choppy consolidation; current price above open of the candle.
- Volume is favorable and mostly buy orders (green candles).
- There is NO nearby resistance within ~$0.20 such as VWAP, daily open, 200 SMA/EMA from hourly/5m/1m, pivot levels, psychological levels (x.50 or x.00), or SPX dynamite levels (every 50 points).
- Ideally price is also above EMA 21 and VWAP.

A+ PUT SETUP mirrors the above but for downside: price below 9 EMA, MACD cross down, red volume, lack of strong support just below, etc.

PUMP vs DUMP
- DUMP if:
  - Strong resistance overhead (VWAP, ORB high, 200 MA on 1h/5m, pivot levels).
  - MACD line on 1-min crosses below signal line (no need to cross zero).
  - High-volume red candle.
  - Price breaks below 9 EMA.
  - Large L2 sell orders appear.
  - Retrace more than 50% downward.
- PUMP if:
  - Strong support nearby (VWAP, ORB low, 200 MA, pivot).
  - MACD line on 1-min crosses above signal line.
  - High-volume green candle.
  - Price reclaims and holds above 9 EMA.
  - Large L2 buy orders.
  - Retrace more than 50% upward.
"""

    template = (
        '[{"ticker":"SPY","bias":"bullish",'
        '"a_plus_call":"Look for micro pullback above 9 EMA with MACD up, no nearby resistance within $0.20, low-volume red candle, and no large L2 sell walls.",'
        '"a_plus_put":"Only if price loses 9 EMA with MACD down and heavy red volume into weak support.",'
        '"pump_or_dump":"PUMP",'
        '"reason":"MACD up, strong green volume, and support at VWAP keep buyers in control."}]'
    )

    user = (
        f"Tickers: {focus}.\n"
        f"Apply the following rules for A+ 0DTE setups and Pump/Dump classification:\n{rules}\n"
        "Return one object per ticker, using the example JSON structure above as a guide."
    )
    config = DESK_CONFIGS["options"]
    return complete(
        system,
        user,
        temperature=config["temperature"],
        max_tokens=config["max_tokens"],
        frequency_penalty=config["frequency_penalty"],
        source="wealth_zero_dte_setups",
    )

_WATCHLIST_CACHE: dict[str, tuple[float, object]] = {}

def _watchlist_cache_key(mode: str, base_tickers: List[str]) -> str:
    normalized = ",".join(_focus_list(base_tickers, limit=8, default=["SPY", "QQQ"]))
    return f"{mode}:{normalized}"

def _perplexity_watchlist(mode: str, base_tickers: List[str], request_id: str | None = None) -> Optional[str]:
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    focus = ", ".join(_focus_list(base_tickers, limit=8, default=["SPY", "QQQ"]))
    if mode == "options":
        count = DESK_CONFIGS["options"]["ticker_count"]
        ask = (
            f"Return {count} comma-separated tickers with the best 0DTE options potential today. "
            "Favor exceptional liquidity, strong intraday momentum/volatility, and reliable options chains. "
            "Include SPY/QQQ only if they are top setups."
        )
    elif mode == "swing":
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
                "You are UpliftPal's live market scout, using up-to-the-minute data to refresh watchlists."
                " Keep the list realistic and grounded in today's flows."
            ),
        },
        {"role": "user", "content": f"Base list: {focus}. {ask} Only output tickers separated by commas."},
    ]
    raw = _perplexity_chat(messages, model=model, temperature=0.2, source=f"wealth_watchlist_{mode}", request_id=request_id)
    if "," not in raw and " " in raw:
        raw = raw.replace(" ", ",")
    return ",".join([token.strip().upper() for token in raw.split(",") if token.strip()])

def _perplexity_watchlist_with_rationale(mode: str, base_tickers: List[str], request_id: str | None = None) -> Optional[str]:
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    focus = ", ".join(_focus_list(base_tickers, limit=8, default=["SPY", "QQQ"]))
    if mode == "options":
        count = DESK_CONFIGS["options"]["ticker_count"]
        ask = (
            f"Return {count} tickers with the best 0DTE options potential today, with a 1-line reason each. "
            "Favor exceptional liquidity, strong intraday momentum/volatility, and reliable options chains. "
            "Include SPY/QQQ only if they are top setups."
        )
    elif mode == "swing":
        count = DESK_CONFIGS["swing"]["ticker_count"]
        ask = (
            f"Return {count} tickers for multi-day swing trades with a 1-line reason each. "
            "Favor liquid names with strong relative strength, at least one sector ETF, and avoid duplicating the base list exactly."
        )
    else:
        count = DESK_CONFIGS["long"]["ticker_count"]
        ask = (
            f"Return {count} tickers for long-term core holdings with a 1-line reason each. "
            "Blend broad-market ETFs plus 1-2 mega-cap growth/healthcare names. "
            "Replace weaker names with higher quality or defensive plays."
        )
    messages = [
        {
            "role": "system",
            "content": (
                "You are UpliftPal's live market scout, using up-to-the-minute data to refresh watchlists."
                " Keep the list realistic and grounded in today's flows."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Base list: {focus}. {ask} "
                "Return JSON only as an array of objects: "
                '[{"ticker":"VOO","reason":"Broad US equity exposure with steady inflows."}].'
            ),
        },
    ]
    return _perplexity_chat(
        messages,
        model=model,
        temperature=0.2,
        source=f"wealth_watchlist_{mode}_rationale",
        request_id=request_id,
    )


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
                "reason": reason.strip() or "Strong liquidity and quality fit for this strategy.",
            }
        )
        if len(tickers) >= size:
            break
    return tickers, rationale


def _parse_ticker_list(raw: str, size: int) -> list[str]:
    if not raw:
        return []
    text = str(raw).replace("\n", " ").replace(";", ",")
    items = re.split(r"[,\s]+", text)
    tickers = []
    for item in items:
        if not item:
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


def generate_watchlist_suggestion(mode: str, base_tickers: List[str], with_rationale: bool = False, force: bool = False):
    """Ask AI for a compact, theme-specific watchlist."""
    mode = mode.lower()
    req_id = _new_request_id("watchlist")
    key = _watchlist_cache_key(mode, base_tickers)
    cache_ttl = _watchlist_cache_ttl(mode)
    if with_rationale:
        key = f"{key}:rationale"
    now = time.time()
    cached = _WATCHLIST_CACHE.get(key)
    if cache_ttl > 0 and not force and cached and (now - cached[0]) < cache_ttl:
        if _ai_logging_enabled():
            _ai_log_info("watchlist cache hit mode=%s req_id=%s", mode, req_id)
        return cached[1]
    started = time.monotonic()
    if with_rationale:
        if mode == "options":
            config = DESK_CONFIGS["options"]
        else:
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
            rationale = [
                {
                    "ticker": ticker,
                    "reason": "Strong liquidity and quality fit for this strategy.",
                }
                for ticker in tickers[:count]
            ]
            raw = suggestion
            if _ai_logging_enabled() and tickers:
                _ai_log_info("watchlist source=Sonar mode=%s rationale=fallback req_id=%s", mode, req_id)
        payload = {"tickers": tickers[:count], "rationale": rationale[:count], "raw": raw}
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
        )
        if mode == "options":
            config = DESK_CONFIGS["options"]
            count = config["ticker_count"]
            user = (
                f"Return {count} tickers (comma separated, no prose) for 0DTE options setups today. "
                "Favor the most liquid, high-momentum names with strong intraday volatility and reliable options chains. "
                "Include SPY/QQQ only if they are true top setups. "
                f"Start from the base list ({focus}) but replace weaker names with stronger 0DTE candidates."
            )
        elif mode == "swing":
            config = DESK_CONFIGS["swing"]
            count = config["ticker_count"]
            user = (
                f"Return {count} tickers (comma separated, no prose) for multi-day swing trades. "
                f"Start from the base list but only keep high-conviction names; replace weaker names with stronger momentum/liquidity. "
                f"Include at least one sector ETF or mega-cap. Avoid returning the exact base list unless every name is truly best-in-class. "
                f"Base list: {focus}."
            )
        else:
            config = DESK_CONFIGS["long"]
            count = config["ticker_count"]
            user = (
                f"Return {count} tickers (comma separated, no prose) for long-term core holds. "
                f"Blend broad-market ETFs plus 1-2 mega-cap growth/healthcare names. Keep only highest conviction from the base; replace weaker names with higher quality or defensive tilt. "
                f"Avoid returning the exact base list unless it is already optimal. Base list: {focus}."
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
    return suggestion

def generate_workout(goal: str, level: str, minutes: int = 30) -> str:
    system = "You are a certified trainer creating safe, efficient workouts."
    duration = max(int(minutes or 30), 5)
    equipment_note = "Use bodyweight only; no equipment." if duration <= 15 else "Allow light equipment (bands/dumbbells)."
    user = (
        f"Create a {duration}-minute workout for goal={goal}, level={level}. "
        f"{equipment_note} "
        "Format as 6-9 concise lines with short section labels (Warmup, Main, Finisher, Cooldown). "
        "Use lightweight emoji for visual cues and keep it crisp."
    )
    return health_complete(system, user, source="health_workout")

def analyze_meal(description: str, photo: Optional[bytes] = None, photo_mime: Optional[str] = None) -> str:
    system = "Estimate macros (protein, carbs, fats) and calories."
    user_text = f"Estimate macros and calories for: {description}. Output in a small table."

    if not photo:
        return health_complete(system, user_text, source="health_meal_text")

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
        return f"[AI error: {e}]"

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

_MARKET_TONE_CACHE: dict[str, tuple[float, str]] = {}
_OPTIONS_DESK_CACHE: dict[str, tuple[float, dict]] = {}
_OPTIONS_DESK_LAST_GOOD: dict[str, dict] = {}
_LEVELS_CACHE: dict[str, tuple[float, list]] = {}
_LEVELS_LAST_GOOD: dict[str, list] = {}

def _tone_cache_key(tickers: List[str]) -> str:
    cleaned: list[str] = []
    for symbol in tickers[:12]:
        token = (symbol or "").strip().upper()
        if token and token not in cleaned:
            cleaned.append(token)
    if not cleaned:
        cleaned = ["SPY", "QQQ"]
    return ",".join(cleaned)

def _perplexity_market_tone(tickers: List[str]) -> str:
    if not _sonar_configured_for_wealth():
        return ""
    configured_model = _perplexity_default_model()
    focus = ", ".join(tickers[:8]) or "SPX, QQQ"
    system = (
        "You are an intraday U.S. equities strategist. "
        "Blend real-time flows, news, and macro catalysts into a tight desk read."
    )
    user = (
        f"Watchlist: {focus}. Write EXACTLY two sentences under 70 words total with no bracketed citations. "
        "Sentence 1 = describe S&P 500 / Nasdaq direction and the catalysts or tickers driving it right now. "
        "Sentence 2 = spell out one opportunity or risk, calling out the tickers or sectors to watch."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return _perplexity_chat(messages, model=configured_model, temperature=0.25, source="wealth_market_tone")

def _openai_market_tone(tickers: List[str]) -> str:
    focus = ", ".join(tickers)
    system = (
        "You are an equity desk strategist writing a quick tape read. "
        "Write 2 tight sentences separated by a newline. "
        "Line 1 = overall tone + catalysts. Line 2 = actionable takeaway for active investors."
    )
    user = f"Symbols: {focus}. Deliver the tape read."
    return complete(system, user, temperature=0.2, source="wealth_market_tone_openai")

def summarize_market_sentiment(tickers: List[str], cache_ttl: int | None = None) -> str:
    key = _tone_cache_key(tickers)
    now = time.time()
    cached = _MARKET_TONE_CACHE.get(key)
    effective_ttl = _options_cache_ttl_default() if cache_ttl is None else cache_ttl
    if effective_ttl > 0 and cached and (now - cached[0]) < effective_ttl:
        return cached[1]
    summary = ""
    try:
        summary = _perplexity_market_tone(tickers)
    except Exception as exc:
        logger.warning("perplexity tone summary failed: %s", exc)
        summary = ""
    if not summary:
        logger.warning("sonar fallback source=wealth_market_tone reason=empty_summary")
        summary = _openai_market_tone(tickers)
    if effective_ttl > 0:
        _MARKET_TONE_CACHE[key] = (now, summary)
    return summary

def _clean_json_text(raw: str) -> str:
    if not raw:
        return ""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return text


def _extract_structured_json_block(text: str):
    if not text:
        return None
    decoder = json.JSONDecoder()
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


def _pulse_watch_list(blocks) -> list[dict[str, str]]:
    """Normalize AI payload for long/short watchlists."""
    if not blocks:
        return []
    normalized: list[dict[str, str]] = []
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
        if not reason:
            reason = "Monitoring price action."
        normalized.append({"ticker": ticker, "reason": reason})
        if len(normalized) >= 3:
            break
    return normalized


def _normalize_market_pulse(payload) -> dict:
    """Ensure dashboard pulse payload always has summary + lists."""
    summary = ""
    if isinstance(payload, dict):
        summary = str(payload.get("summary") or payload.get("pulse") or "").strip()
        long_watch = _pulse_watch_list(payload.get("long_watch") or payload.get("topLong"))
        short_watch = _pulse_watch_list(payload.get("short_watch") or payload.get("topShort"))
    else:
        summary = str(payload or "").strip()
        long_watch = []
        short_watch = []
    return {
        "summary": summary,
        "long_watch": long_watch,
        "short_watch": short_watch,
    }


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
    return {"tip": tip, "extra": extra, "stat": stat, "routine": routine_items[:3], "trend": trend}

def _focus_list(items: List[str], *, limit: int, default: list[str]) -> list[str]:
    cleaned: list[str] = []
    for symbol in items[:limit]:
        token = (symbol or "").strip().upper()
        if token and token not in cleaned:
            cleaned.append(token)
    return cleaned or default[:limit]

def _perplexity_wealth_payload(
    options: List[str],
    swing: List[str],
    long_list: List[str],
    *,
    capital: float,
    risk_pct: float,
    model: str,
    request_id: str | None = None,
) -> dict:
    options_focus = _focus_list(options, limit=8, default=["SPY", "QQQ"])
    swing_focus = _focus_list(swing, limit=6, default=options_focus)
    long_focus = _focus_list(long_list, limit=6, default=["VTI", "VOO"])
    capital_value = max(capital, 1000.0)
    risk_pct_value = max(risk_pct, 0.25)
    as_of = datetime.now(ET_ZONE).strftime("%A, %B %d, %Y at %I:%M %p ET").lstrip("0")
    schema = (
        '{"summary":"Sentence one. Sentence two.",'
        '"tape":[{"ticker":"SPY","bias":"bullish","score":74,"note":"Flows favor semis as yields slip."}],'
        '"setups":[{"ticker":"SPY","bias":"bullish","a_plus_call":"Call entry details.","a_plus_put":"Put entry details.",'
        '"pump_or_dump":"PUMP","reason":"Why control favors bulls or bears."}],'
        '"levels":[{"ticker":"SPY","ph":522.0,"pl":514.0,"r1":526.0,"s1":512.0,"vwap":518.5}],'
        '"swing_briefs":[{"ticker":"NVDA","entry":482.5,"target":510.0,"momentum":"Earnings gap holding above VWAP."}],'
        '"swing_sizing":[{"ticker":"NVDA","risk_pct":2.0,"position_size":25,"entry":482.5,"stop":476.0,"target":508.0,'
        '"risk_per_trade":500,"r_multiple":2.5}],'
        '"long_outlook":[{"ticker":"AAPL","thesis":"Accumulating on services growth and AI tailwinds.","rating":"Overweight"}],'
        '"long_updates":[{"ticker":"AAPL","action":"Add 0.25R on dips toward 190.","note":"Holding above 50d MA with steady inflows.",'
        '"ma50":190.5,"ma200":182.3}]}'
    )
    user = (
        f"Options focus: {', '.join(options_focus)}. Swing focus: {', '.join(swing_focus)}. "
        f"Long allocation list: {', '.join(long_focus)}. "
        f"Swing account capital ≈ ${capital_value:,.0f} with {risk_pct_value:.2f}% risk per trade. "
        f"Today is {as_of}. Use only sources published within the past 24 hours. "
        "Respond ONLY with compact JSON exactly matching this schema: "
        f"{schema} "
        "All prices/levels must be realistic for today’s U.S. market session (use current quotes, not historical). "
        "If you cannot confidently confirm a ticker's current price, omit it from levels; keep other sections populated. "
        "If you cannot verify any levels, return an empty levels array but still return summary/tape/setups. "
        "summary = exactly two sentences (<70 words) stating risk-on/off/chop plus catalysts—no bracketed citations. "
        "Highlight lead sectors, laggards, and ticker-specific catalysts. "
        "tape = up to six tickers with bias (bullish/bearish/neutral), 0-100 score, and a <=20 word catalyst note. "
        "setups = up to six A+ scalper ideas referencing provided tickers; include precise call/put entries highlighting micro structure and pump_or_dump classification with a one-line reason. "
        "levels = up to eight tickers with realistic PH/PL (previous high/low), R1/S1 (nearby resistance/support), and VWAP for today—return floats rounded to one decimal. "
        "PH/PL/R1/S1/VWAP must be within ±15% of the confirmed spot price; if you can't meet that rule, skip the ticker. "
        "swing_briefs = up to six names with realistic entry/target plus a short momentum sentence. "
        "swing_sizing = for the same names, compute risk_pct, position_size, entry, stop, target, risk_per_trade, and reward multiple using the provided capital and risk pct. "
        "long_outlook = up to four holdings with thesis + rating (Overweight/Neutral/Trim). "
        "long_updates = up to four specific actions (add/trim/hold) with a one-line rationale referencing moving averages, macro catalysts, or flows. "
        "Each long_update must include ma50 and ma200 (floats, daily moving averages) for the ticker."
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are UpliftPal's intraday U.S. equity markets desk analyst. "
                "Your job is to give precise, actionable insight for short-duration traders. "
                "Blend verified live headlines, macro updates, index/sector flow, and ETF leadership with an emphasis on what traders can use right now. "
                "Tone = crisp, level-oriented desk commentary—no vague statements, no macro lectures. Anchor every insight to current market conditions."
            ),
        },
        {"role": "user", "content": user},
    ]
    raw = _perplexity_chat(
        messages,
        model=model,
        temperature=0.25,
        source="wealth_tone_payload",
        request_id=request_id,
    )
    cleaned = _clean_json_text(raw)
    def _repair_json_text(text: str) -> str:
        if not text:
            return text
        stack = []
        in_string = False
        escape = False
        last_quote_index = None
        for idx, char in enumerate(text):
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                    last_quote_index = idx
                continue
            if char == '"':
                in_string = True
                last_quote_index = idx
                continue
            if char in "{[":
                stack.append(char)
                continue
            if char in "}]" and stack:
                stack.pop()
        repaired = text
        if in_string and last_quote_index is not None:
            repaired = repaired[: last_quote_index + 1]
        if stack:
            closers = "".join("}" if opener == "{" else "]" for opener in reversed(stack))
            repaired += closers
        return repaired

    def _try_parse_payload(text: str):
        if not text:
            return None, None
        sanitized = re.sub(r",\s*([}\]])", r"\1", text)
        repaired = _repair_json_text(text)
        repaired_sanitized = re.sub(r",\s*([}\]])", r"\1", repaired)
        for candidate, label in (
            (text, "json"),
            (sanitized, "json_sanitized"),
            (repaired, "json_repaired"),
            (repaired_sanitized, "json_repaired_sanitized"),
        ):
            try:
                return json.loads(candidate), label
            except Exception:
                continue
        last_end = max(text.rfind("}"), text.rfind("]"))
        if last_end > 0:
            snippet = text[: last_end + 1]
            for candidate, label in (
                (snippet, "json_truncated"),
                (_repair_json_text(snippet), "json_truncated_repaired"),
            ):
                candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
                try:
                    return json.loads(candidate), label
                except Exception:
                    pass
        return None, None
    try:
        data, parse_method = _try_parse_payload(cleaned)
        if data is None:
            raise ValueError("primary parse failed")
    except Exception as exc:
        raw_text = cleaned or raw or ""
        snippet = raw_text[:1200]
        if _ai_logging_enabled():
            logger.warning(
                "perplexity wealth payload parse failed; trying fallback chars=%s snippet=%r",
                len(raw_text),
                snippet,
            )
        else:
            logger.warning(
                "perplexity wealth payload parse failed; trying fallback chars=%s",
                len(raw_text),
            )
        data = _extract_structured_json_block(cleaned) or _extract_structured_json_block(raw or "")
        if not isinstance(data, dict):
            if _ai_logging_enabled():
                logger.warning("perplexity wealth payload fallback failed; snippet=%r", snippet)
            else:
                logger.warning("perplexity wealth payload fallback failed")
            raise ValueError(f"Perplexity wealth payload not valid JSON: {exc}") from exc
        logger.warning("perplexity wealth payload recovered via structured JSON fallback")
        parse_method = "structured_fallback"
    if not isinstance(data, dict):
        raise ValueError("Perplexity wealth payload must be a JSON object")
    if _ai_logging_enabled():
        _ai_log_info(
            "perplexity wealth payload parsed via %s chars=%s",
            parse_method or "unknown",
            len(cleaned or raw or ""),
        )
    data.setdefault("summary", "")
    data.setdefault("tape", data.get("entries") or [])
    data.setdefault("setups", [])
    data.setdefault("levels", [])
    data.setdefault("swing_briefs", [])
    data.setdefault("swing_sizing", [])
    data.setdefault("long_outlook", [])
    data.setdefault("long_updates", [])
    return {
        "summary": (data.get("summary") or "").strip(),
        "entries": data.get("tape") or data.get("entries") or [],
        "setups": data.get("setups") or [],
        "levels": data.get("levels") or data.get("level_grid") or [],
        "swing_briefs": data.get("swing_briefs") or data.get("swing") or [],
        "swing_sizing": data.get("swing_sizing") or data.get("sizing") or [],
        "long_outlook": data.get("long_outlook") or data.get("long") or [],
        "long_updates": data.get("long_updates") or data.get("position_updates") or [],
        "raw": raw,
    }

def _fallback_wealth_payload() -> Optional[dict]:
    system = (
        "You are UpliftPal’s intraday U.S. equities desk analyst. "
        "Output concise, actionable insights tied directly to what U.S. markets are doing right now. "
        "No speculation or generic commentary."
    )
    schema = (
        '{"summary":"Two-sentence actionable intraday read.",'
        '"levels":{"SPY":{"upside":"###","downside":"###"},"QQQ":{"upside":"###","downside":"###"}},'
        '"themes":["Theme 1","Theme 2","Theme 3"],'
        '"ideas":{"long":["Ticker 1","Ticker 2"],"short":["Ticker 1","Ticker 2"]}}'
    )
    user = (
        f"Today is {datetime.now(ET_ZONE).strftime('%A, %B %d, %Y at %I:%M %p ET').lstrip('0')}. "
        f"Return JSON exactly matching {schema}. "
        "Summary = two sentences (trend + catalyst/flow). "
        "Provide upside/downside levels for SPY and QQQ (spot +/- context). "
        "Themes = concise phrases describing leadership/laggards or flow tone. "
        "Ideas.long/short = tickers relevant to today’s tape."
    )
    try:
        raw = complete(system, user, temperature=0.4)
    except Exception as exc:
        logger.warning("wealth fallback prompt failed: %s", exc)
        return None
    text = _clean_json_text(raw)
    try:
        data = json.loads(text)
    except Exception as exc:
        logger.warning("wealth fallback JSON parse failed: %s", exc)
        return None
    if not isinstance(data, dict):
        return None
    levels = data.get("levels") or {}
    converted_levels = []
    for symbol in ("SPY", "QQQ"):
        info = levels.get(symbol) or {}
        upside = info.get("upside")
        downside = info.get("downside")
        try:
            up_val = float(str(upside).replace(",", ""))
        except (TypeError, ValueError, AttributeError):
            up_val = None
        try:
            down_val = float(str(downside).replace(",", ""))
        except (TypeError, ValueError, AttributeError):
            down_val = None
        converted_levels.append(
            {
                "ticker": symbol,
                "ph": up_val,
                "r1": up_val,
                "pl": down_val,
                "s1": down_val,
                "vwap": None,
            }
        )
    ideas = data.get("ideas") or {}
    long_outlook = [
        {"ticker": str(t).strip().upper(), "thesis": "Fallback long focus", "rating": "Overweight"}
        for t in (ideas.get("long") or [])
        if str(t).strip()
    ]
    entries = []
    themes = data.get("themes") or []
    for idx, theme in enumerate(themes):
        note = str(theme).strip()
        if not note:
            continue
        entries.append({"ticker": f"T{idx+1}", "bias": "Neutral", "score": 60, "note": note})
    return {
        "summary": (data.get("summary") or "").strip(),
        "entries": entries,
        "setups": [],
        "levels": converted_levels,
        "swing_briefs": [],
        "swing_sizing": [],
        "long_outlook": long_outlook,
        "long_updates": [],
        "raw": text,
    }

def _wealth_cache_key(
    options: List[str],
    swing: List[str],
    long_list: List[str],
    capital: float,
    risk_pct: float,
) -> str:
    parts = [
        "opt:" + ",".join(_focus_list(options, limit=8, default=["SPY", "QQQ"])),
        "s:" + ",".join(_focus_list(swing, limit=6, default=["SPY", "QQQ"])),
        "l:" + ",".join(_focus_list(long_list, limit=6, default=["VTI", "VOO"])),
        f"cap:{round(capital or 0, 2)}",
        f"risk:{round(risk_pct or 0, 3)}",
    ]
    return "|".join(parts)

def market_tone_and_setups(
    options: List[str],
    swing: List[str] | None = None,
    long_list: List[str] | None = None,
    capital: float | None = None,
    risk_fraction: float | None = None,
    cache_ttl: int | None = None,
) -> Optional[dict]:
    """Fetch combined market tape + swing/long intel from Perplexity (cached)."""
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    swing = swing or []
    long_list = long_list or []
    capital_value = capital or 25000.0
    risk_pct_value = (risk_fraction or 0.02) * 100.0
    key = _wealth_cache_key(options, swing, long_list, capital_value, risk_pct_value)
    now = time.time()
    cached = _OPTIONS_DESK_CACHE.get(key)
    effective_ttl = _options_cache_ttl_default() if cache_ttl is None else cache_ttl
    if effective_ttl > 0 and cached and (now - cached[0]) < effective_ttl:
        if _ai_logging_enabled():
            _ai_log_info("wealth options cache hit key=%s req_id=%s", key, _new_request_id("wealth"))
        return cached[1]
    req_id = _new_request_id("wealth")
    started = time.monotonic()
    payload: Optional[dict] = None
    try:
        payload = _perplexity_wealth_payload(
            options,
            swing,
            long_list,
            capital=capital_value,
            risk_pct=risk_pct_value,
            model=model,
            request_id=req_id,
        )
    except Exception as exc:
        logger.warning("perplexity wealth payload failed: %s", exc)
        payload = None
    if payload:
        if effective_ttl > 0:
            _OPTIONS_DESK_CACHE[key] = (now, payload)
        _OPTIONS_DESK_LAST_GOOD[key] = payload
        if _ai_logging_enabled():
            duration_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info("wealth options source=Sonar key=%s duration_ms=%s req_id=%s", key, duration_ms, req_id)
        return payload
    fallback_payload = _OPTIONS_DESK_LAST_GOOD.get(key)
    if fallback_payload:
        _ai_log_info("wealth options source=Cache key=%s req_id=%s", key, req_id)
        return fallback_payload
    fallback_payload = _fallback_wealth_payload()
    if fallback_payload:
        _ai_log_info("wealth options source=OpenAI key=%s req_id=%s", key, req_id)
        return fallback_payload
    return None

def _levels_cache_key(tickers: List[str]) -> str:
    return ",".join(_focus_list(tickers, limit=8, default=["SPY", "QQQ"]))

def _perplexity_levels_grid(tickers: List[str], model: str, request_id: str | None = None) -> list[dict]:
    focus = _focus_list(tickers, limit=8, default=["SPY", "QQQ"])
    as_of = datetime.now(ET_ZONE).strftime("%A, %B %d, %Y at %I:%M %p ET").lstrip("0")
    schema = '[{"ticker":"NVDA","price":181.5,"ph":186.0,"pl":174.2,"r1":192.0,"s1":170.0,"vwap":182.3}]'
    user = (
        f"Tickers: {', '.join(focus)}. Today is {as_of}. Provide JSON exactly matching {schema}. "
        "Confirm each ticker's current U.S. trading price from sources published within the past 24 hours. "
        "Only include a ticker if you can confidently verify its spot price; otherwise omit it. "
        "If you cannot verify any tickers, return an empty JSON array. "
        "Each field must be a number rounded to one decimal place. "
        "ph/pl = intraday or most recent swing high/low; r1/s1 = nearest resistance/support; "
        "vwap = today's VWAP. Ensure ph, pl, r1, s1, and vwap are all within ±15% of the verified spot price."
    )
    messages = [
        {
            "role": "system",
            "content": "You are a real-time technical desk assistant. Use current market data only.",
        },
        {"role": "user", "content": user},
    ]
    raw = _perplexity_chat(
        messages,
        model=model,
        temperature=0.2,
        source="wealth_levels_grid",
        request_id=request_id,
    )
    cleaned = _clean_json_text(raw)
    def _repair_json_text(text: str) -> str:
        if not text:
            return text
        stack = []
        in_string = False
        escape = False
        last_quote_index = None
        for idx, char in enumerate(text):
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                    last_quote_index = idx
                continue
            if char == '"':
                in_string = True
                last_quote_index = idx
                continue
            if char in "{[":
                stack.append(char)
                continue
            if char in "}]" and stack:
                stack.pop()
        repaired = text
        if in_string and last_quote_index is not None:
            repaired = repaired[: last_quote_index + 1]
        if stack:
            closers = "".join("}" if opener == "{" else "]" for opener in reversed(stack))
            repaired += closers
        return repaired

    def _try_parse_levels(text: str):
        if not text:
            return None, None
        sanitized = re.sub(r",\s*([}\]])", r"\1", text)
        repaired = _repair_json_text(text)
        repaired_sanitized = re.sub(r",\s*([}\]])", r"\1", repaired)
        for candidate, label in (
            (text, "json"),
            (sanitized, "json_sanitized"),
            (repaired, "json_repaired"),
            (repaired_sanitized, "json_repaired_sanitized"),
        ):
            try:
                return json.loads(candidate), label
            except Exception:
                continue
        last_end = max(text.rfind("}"), text.rfind("]"))
        if last_end > 0:
            snippet = text[: last_end + 1]
            for candidate, label in (
                (snippet, "json_truncated"),
                (_repair_json_text(snippet), "json_truncated_repaired"),
            ):
                candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
                try:
                    return json.loads(candidate), label
                except Exception:
                    pass
        return None, None
    try:
        data, parse_method = _try_parse_levels(cleaned)
        if data is None:
            raise ValueError("primary parse failed")
    except Exception as exc:
        raw_text = cleaned or raw or ""
        snippet = raw_text[:1200]
        if _ai_logging_enabled():
            logger.warning(
                "perplexity levels grid parse failed; trying fallback chars=%s snippet=%r",
                len(raw_text),
                snippet,
            )
        else:
            logger.warning(
                "perplexity levels grid parse failed; trying fallback chars=%s",
                len(raw_text),
            )
        data = _extract_structured_json_block(cleaned) or _extract_structured_json_block(raw or "")
        if isinstance(data, dict):
            levels = data.get("levels")
            if isinstance(levels, list):
                data = levels
            elif isinstance(levels, dict):
                data = [
                    {"ticker": k, **(v or {})}
                    for k, v in levels.items()
                    if isinstance(v, dict)
                ]
        if not isinstance(data, list):
            if _ai_logging_enabled():
                logger.warning("perplexity levels grid fallback failed; snippet=%r", snippet)
            else:
                logger.warning("perplexity levels grid fallback failed")
            raise ValueError(f"Perplexity levels grid invalid JSON: {exc}") from exc
        logger.warning("perplexity levels grid recovered via structured JSON fallback")
        parse_method = "structured_fallback"
    if _ai_logging_enabled():
        _ai_log_info(
            "perplexity levels grid parsed via %s chars=%s",
            parse_method or "unknown",
            len(cleaned or raw or ""),
        )
    if not isinstance(data, list):
        raise ValueError("Perplexity levels grid must return a JSON array")
    cleaned = []
    for block in data:
        if not isinstance(block, dict):
            continue
        ticker = (block.get("ticker") or "").upper()
        if not ticker:
            continue
        try:
            cleaned.append(
                {
                    "ticker": ticker,
                    "price": round(float(block.get("price")), 2),
                    "ph": round(float(block.get("ph")), 2),
                    "pl": round(float(block.get("pl")), 2),
                    "r1": round(float(block.get("r1")), 2),
                    "s1": round(float(block.get("s1")), 2),
                    "vwap": round(float(block.get("vwap")), 2),
                }
            )
        except (TypeError, ValueError):
            continue
    return cleaned

def market_levels_snapshot(tickers: List[str], cache_ttl: int | None = None) -> Optional[list]:
    if not _sonar_configured_for_wealth():
        return None
    model = _perplexity_default_model()
    key = _levels_cache_key(tickers)
    now = time.time()
    cached = _LEVELS_CACHE.get(key)
    effective_ttl = _levels_cache_ttl_default() if cache_ttl is None else cache_ttl
    if effective_ttl > 0 and cached and (now - cached[0]) < effective_ttl:
        if _ai_logging_enabled():
            _ai_log_info("wealth levels cache hit key=%s req_id=%s", key, _new_request_id("levels"))
        return cached[1]
    req_id = _new_request_id("levels")
    started = time.monotonic()
    payload: Optional[list] = None
    try:
        payload = _perplexity_levels_grid(tickers, model, request_id=req_id)
    except Exception as exc:
        logger.warning("perplexity levels grid failed: %s", exc)
        payload = None
    if payload:
        if effective_ttl > 0:
            _LEVELS_CACHE[key] = (now, payload)
        _LEVELS_LAST_GOOD[key] = payload
        if _ai_logging_enabled():
            duration_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info("wealth levels source=Sonar key=%s duration_ms=%s req_id=%s", key, duration_ms, req_id)
        return payload
    backup = _LEVELS_LAST_GOOD.get(key)
    if backup:
        _ai_log_info("wealth levels source=Cache key=%s req_id=%s", key, req_id)
        return backup
    return None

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
def cached_brief_snapshot(key: str) -> Optional[Any]:
    cached = _BRIEF_CACHE.get(key)
    if not cached:
        return None
    ttl = _brief_cache_ttl(key)
    if ttl <= 0:
        return None
    cached_at, value = cached
    if (time.time() - cached_at) >= ttl:
        _BRIEF_CACHE.pop(key, None)
        return None
    return value

def _cached_brief(key: str, generator):
    snapshot = cached_brief_snapshot(key)
    if snapshot is not None:
        if _ai_logging_enabled():
            _ai_log_info("brief cache hit key=%s req_id=%s", key, _new_request_id("brief"))
        return snapshot
    result = generator()
    cacheable = True
    value = result
    if isinstance(result, tuple):
        value, cacheable = result
    ttl = _brief_cache_ttl(key)
    if cacheable and ttl > 0:
        _BRIEF_CACHE[key] = (time.time(), value)
    return value

def daily_wealth_brief(wealth_profile: str, tickers: str, source: str | None = None) -> dict:
    """Simple-market digest for the dashboard."""
    profile = (wealth_profile or "foundation").strip().lower() or "foundation"
    tickers_value = (tickers or "").strip()
    cache_key = wealth_brief_cache_key(profile, tickers_value)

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
            "i cannot accurately describe",
            "if you share those details",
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
        if profile == "foundation":
            schema = (
                '{"headline":"Short headline.","what_happened":"1-2 sentences.","why_it_matters":"1 sentence.",'
                '"today_step":"1 action.","learn":"1 micro concept."}'
            )
            system = (
                "You are UpliftPal, a calm, plain-English wealth coach for first-time investors. "
                "Use friendly language, no jargon walls, and no hype. Define any unavoidable term in one line. "
                "Never mention options, swing trades, or leverage. Keep it short and actionable."
            )
            watchlist_line = (
                f"User watchlist: {tickers_value}."
                if tickers_value
                else "User watchlist: none provided."
            )
            user = (
                f"Return JSON exactly matching {schema}. "
                "headline = 3-6 words. what_happened = 1-2 sentences about today's broad market mood. "
                "why_it_matters = 1 sentence in plain English. today_step = one tiny action anyone can do today. "
                "learn = one micro concept (define it in the same sentence). "
                "Avoid tickers unless the watchlist below is clearly user-curated; if you must mention one, explain it. "
                f"{watchlist_line}"
            )
            try:
                raw = complete(system, user, temperature=0.45, source=source or "dashboard_wealth")
            except Exception as exc:
                return _normalize_foundation_wealth_brief({"headline": "[AI delay]", "why_it_matters": str(exc)}), False
            text = _clean_json_text(raw)
            try:
                data = json.loads(text)
            except Exception:
                data = raw
            normalized = _normalize_foundation_wealth_brief(data)
            if normalized.get("headline") or normalized.get("summary"):
                if _ai_logging_enabled():
                    duration_ms = int((time.monotonic() - started) * 1000)
                    _ai_log_info(
                        "dashboard wealth source=OpenAI profile=%s duration_ms=%s req_id=%s",
                        profile,
                        duration_ms,
                        req_id,
                    )
                return normalized, True
            return _normalize_foundation_wealth_brief({"headline": "Wealth Snapshot", "today_step": "Check your spending plan."}), False

        sonar_note: dict | str = {}
        try:
            sonar_note = _perplexity_market_context(source=source, request_id=req_id)
        except Exception as exc:
            logger.warning("perplexity market context failed: %s", exc)
            logger.warning("sonar fallback source=%s reason=market_context_error", source or "dashboard_wealth")
            sonar_note = {}
        normalized_note = _normalize_market_pulse(sonar_note)
        summary = normalized_note.get("summary") or ""
        if summary and not _looks_like_refusal(summary):
            if _ai_logging_enabled():
                duration_ms = int((time.monotonic() - started) * 1000)
                _ai_log_info(
                    "dashboard wealth source=Sonar profile=%s source_tag=%s duration_ms=%s req_id=%s",
                    profile,
                    source or "dashboard_wealth",
                    duration_ms,
                    req_id,
                )
            return normalized_note, True
        # Do not cache the fallback so each dashboard load retries Perplexity until it recovers.
        logger.warning("sonar fallback source=%s reason=market_context_refusal", source or "dashboard_wealth")
        fallback_note = _fallback_market_brief()
        if _ai_logging_enabled():
            duration_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info(
                "dashboard wealth source=OpenAI profile=%s source_tag=%s duration_ms=%s req_id=%s",
                profile,
                source or "dashboard_wealth",
                duration_ms,
                req_id,
            )
        return fallback_note, False
    return _cached_brief(cache_key, _generate)

def daily_health_brief(health_goal: str, fitness_level: str, source: str | None = None) -> dict:
    """Quick mind-body spark plus a trending headline for the dashboard."""
    goal_value = (health_goal or "recomp").strip()
    level_value = (fitness_level or "intermediate").strip()
    cache_key = health_brief_cache_key(goal_value, level_value)

    def _generate():
        req_id = _new_request_id("dash_health")
        started = time.monotonic()
        schema = '{"tip":"One short micro-action users can try now.","extra":"One hype or clever bonus action line.","stat":"A surprising or screenshot-worthy data fact.","routine":["Quick step 1","Quick step 2"],"trend":{"title":"A trending wellness headline","insight":"Why this matters in <=30 words.","bonus":"Social proof or celeb reference","color":"A 30-word sensory vibe builder describing the look/feel/mood"}}'
        system = (
            "You are a joyful, hype-yet-grounded high-performance coach for Gen Z and millennials. "
            "You combine evidence-backed wellness with the energy of a creator who lives on TikTok, Reddit, YouTube Shorts, Strava, WHOOP/8Sleep communities, and celeb performance routines. "
            "Serve one high-impact 'scroll-stopping' micro-insight users want to check multiple times a day. "
            "It must feel fresh, real, and non-generic—like something a best friend deep into wellness would send them. "
            "Tone: energetic but not cringe, short, punchy, dopamine-snappy, personal but not personalized. No clichés. Use real cultural cues (creators, athletes, micro-trends, tech, wellness gear). Everything must feel usable today."
        )
        user = (
            f"Return JSON exactly matching {schema}. "
            f"User goal: {goal_value or 'recomp'}. Fitness level: {level_value or 'intermediate'}. "
            "If the user is a beginner, keep actions simple, low-volume, and safe. "
            "If advanced, include precise cues, higher intensity options, and nuanced recovery tips. "
            "tip = 1-2 sentences highlighting ONE micro action they can try now. "
            "extra = a hype or clever bonus action line (<=18 words). "
            "stat = a surprising or screenshot-worthy data fact (<=18 words). "
            "routine = array of 2-3 quick steps (<=12 words each). "
            "trend.title = 2-5 word headline for a mind/body moment trending in the last 24h (social buzz, celeb routine, science headline). "
            "trend.insight = <=30 words explaining why this matters. "
            "trend.bonus = <=25 words referencing who is hyping it (creator, athlete, celeb, or social stat). "
            "trend.color = <=30 words evoking a sensory/mood vibe. "
            "Close with one hypey, ultra-actionable 'do this → get that' cue Gen Z lives for—e.g., '5 pulse squats = lifted glutes'. "
            "Avoid repetition across days; every output must feel new. "
            "Incorporate emerging trends like mobility snacks, circadian stacking, slow caffeine, micro-dopamine rituals, focus stacks, nutrition swaps, zone-2 hacks, mental pattern interrupts, breathwork for screen fatigue, or creator-popular tools."
        )
        try:
            if source == "dashboard_health" or _dashboard_health_provider() == "openai":
                raw = complete(system, user, temperature=0.55, source=source)
            else:
                raw = health_complete(system, user, temperature=0.55, source=source or "dashboard_health")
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
            if _ai_logging_enabled():
                duration_ms = int((time.monotonic() - started) * 1000)
                _ai_log_info(
                    "dashboard health source=%s goal=%s level=%s duration_ms=%s req_id=%s",
                    _dashboard_health_provider() or "unknown",
                    goal_value or "recomp",
                    level_value or "intermediate",
                    duration_ms,
                    req_id,
                )
            return normalized, True
        # Do not cache fallback payload so we retry for richer data.
        return _fallback_health_brief(), False

    return _cached_brief(cache_key, _generate)

def cached_daily_wealth_brief(wealth_profile: str, tickers: str) -> Optional[dict]:
    return cached_brief_snapshot(wealth_brief_cache_key(wealth_profile, tickers))

def cached_daily_health_brief(health_goal: str, fitness_level: str) -> Optional[dict]:
    return cached_brief_snapshot(health_brief_cache_key(health_goal, fitness_level))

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
    if normalized.startswith("seedream"):
        return "seedream"
    return normalized

def _keyai_model_configs() -> List[tuple[str, str]]:
    model = (KEYAI_IMAGE_EDIT_MODEL or "").strip()
    if not model:
        return []
    provider = _normalized_keyai_provider(KEYAI_IMAGE_PROVIDER)
    return [(provider, model)]

def _keyai_image_configured() -> bool:
    return bool(os.getenv("KEYAI_API_KEY") and _keyai_model_configs())

def _image_provider_sequence() -> List[str]:
    provider = _image_edit_provider()
    if provider == "keyai":
        return ["keyai"] if _keyai_image_configured() else []
    if provider == "openai":
        return ["openai"] if _openai_image_configured() else []
    sequence: List[str] = []
    if _keyai_image_configured():
        sequence.append("keyai")
    if _openai_image_configured():
        sequence.append("openai")
    return sequence

def _model_supports_edit(model: str) -> bool:
    return model in {"gpt-image-1"}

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

def _generate_image(prompt: str, reference_photo: bytes | None = None) -> Optional[str]:
    requested_size = os.getenv("IMAGE_EDIT_SIZE", "512x512")
    #Kris added temporary logging to debug image generation
    _ai_log_info(
        "image config provider=%s model=%s size=%s",
        _image_edit_provider(),
        os.getenv("OPENAI_IMAGE_EDIT_MODEL"),
        os.getenv("IMAGE_EDIT_SIZE"),
    )
    display_dim = _size_to_max_dimension(requested_size)
    candidates = list(_image_model_candidates())
    if not candidates:
        _ai_log_info("image generation skipped; OPENAI_IMAGE_EDIT_MODEL not configured")
        return None
    client = _client()
    last_error: Exception | None = None
    last_model: str | None = None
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
            return image_b64
        except Exception as err:
            last_error = err
            last_model = model
            logger.warning("image generation failed model=%s error=%s", model, err)
            continue
    if last_error:
        print(f"[image-generation-error] model={last_model} prompt={prompt[:60]}... error={last_error}")
    return None

def _keyai_headers() -> dict[str, str]:
    api_key = os.getenv("KEYAI_API_KEY")
    if not api_key:
        raise RuntimeError("KEYAI_API_KEY is not configured")
    return {"Authorization": f"Bearer {api_key}"}

def _keyai_upload_reference(photo_bytes: bytes, mime_type: str | None = None) -> Optional[str]:
    """Upload the member-supplied image so KeyAI can reference it."""
    try:
        encoded = base64.b64encode(photo_bytes).decode("ascii")
    except Exception:
        logger.exception("failed base64 encoding for KeyAI upload")
        return None
    mime = mime_type or "image/jpeg"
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
    return download_url

def _keyai_fetch_image(url: str) -> Optional[str]:
    try:
        response = httpx.get(url, timeout=60)
        response.raise_for_status()
        return base64.b64encode(response.content).decode("ascii")
    except Exception as exc:
        logger.warning("KeyAI image download failed url=%s error=%s", url, exc)
        return None

def _keyai_poll_result(task_id: str, *, attempts: int = 20, delay: float = 3.0) -> Tuple[Optional[str], Optional[str]]:
    params = {"taskId": task_id}
    for attempt in range(attempts):
        try:
            response = httpx.get(
                f"{KEYAI_API_BASE}/api/v1/flux/kontext/record-info",
                params=params,
                headers=_keyai_headers(),
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            logger.warning("KeyAI status check failed task_id=%s attempt=%s error=%s", task_id, attempt + 1, exc)
            time.sleep(delay)
            continue
        code = payload.get("code", 200)
        if code != 200:
            msg = payload.get("msg", "KeyAI status error")
            if code == 401:
                raise KeyAIAuthError(msg)
            logger.warning("KeyAI status error task_id=%s code=%s msg=%s", task_id, code, msg)
            time.sleep(delay)
            continue
        data = payload.get("data") or {}
        status = data.get("successFlag")
        details = data.get("response") or {}
        image_url = details.get("resultImageUrl") or details.get("originImageUrl")
        if status == 1 and image_url:
            return _keyai_fetch_image(image_url), None
        if status not in (None, 0, 2):
            logger.warning(
                "KeyAI task ended without image task_id=%s status=%s error=%s",
                task_id,
                status,
                data.get("errorMessage"),
            )
            return None, data.get("errorMessage") or "KeyAI task failed"
        time.sleep(delay)
    logger.warning("KeyAI task timed out task_id=%s", task_id)
    return None, "KeyAI task timed out"


_SEEDREAM_STATUS_ENDPOINTS: List[tuple[str, str, str]] = [
    ("GET", "/api/v1/jobs/recordInfo", "params"),
    ("POST", "/api/v1/jobs/queryTask", "json"),
    ("GET", "/api/v1/jobs/taskInfo", "params"),
    ("GET", "/api/v1/jobs/getTask", "params"),
]


def _seedream_request(url: str, method: str, payload_type: str, task_id: str) -> Optional[dict]:
    kwargs = {"headers": _keyai_headers(), "timeout": 45}
    if payload_type == "json":
        kwargs["json"] = {"taskId": task_id}
    else:
        kwargs["params"] = {"taskId": task_id}
    try:
        response = httpx.request(method, url, **kwargs)
        if response.status_code == 404:
            logger.debug("Seedream endpoint unavailable url=%s", url)
            return None
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code if exc.response else "n/a"
        if status == 401:
            raise KeyAIAuthError("Seedream authentication failed")
        if status != 404:
            logger.warning("Seedream status error url=%s status=%s", url, status)
        return None
    except Exception as exc:
        logger.warning("Seedream status request failed url=%s error=%s", url, exc)
        return None


def _seedream_extract_url(source) -> Optional[str]:
    if isinstance(source, str):
        text = source.strip()
        if text.startswith("http"):
            return text
        if (text.startswith("{") and text.endswith("}")) or (text.startswith("[") and text.endswith("]")):
            try:
                decoded = json.loads(text)
                return _seedream_extract_url(decoded)
            except Exception:
                return None
        return None
    if isinstance(source, dict):
        for key in ("resultImageUrl", "originImageUrl", "imageUrl", "image_url", "url"):
            value = source.get(key)
            found = _seedream_extract_url(value)
            if found:
                return found
        for key in ("images", "imageUrls", "image_urls", "resultUrls", "result", "resultJson", "output", "data"):
            value = source.get(key)
            found = _seedream_extract_url(value)
            if found:
                return found
    if isinstance(source, list):
        for item in source:
            found = _seedream_extract_url(item)
            if found:
                return found
    return None


def _seedream_status_label(data: dict) -> str:
    raw = (
        data.get("status")
        or data.get("taskStatus")
        or data.get("state")
        or data.get("jobStatus")
        or data.get("successFlag")
    )
    if raw is None:
        return ""
    if isinstance(raw, (int, float)):
        return str(int(raw))
    return str(raw).strip().lower()


def _seedream_poll_result(task_id: str, *, attempts: int = 20, delay: float = 3.0) -> Tuple[Optional[str], Optional[str]]:
    if not task_id:
        return None, "Seedream task id missing"
    for attempt in range(attempts):
        payload: Optional[dict] = None
        for method, path, payload_type in _SEEDREAM_STATUS_ENDPOINTS:
            url = f"{KEYAI_API_BASE}{path}"
            payload = _seedream_request(url, method, payload_type, task_id)
            if payload is not None:
                break
        if not payload:
            time.sleep(delay)
            continue
        code = payload.get("code", 200)
        if code != 200:
            message = payload.get("message") or payload.get("msg") or "Seedream status error"
            if code == 401:
                raise KeyAIAuthError(message)
            logger.warning("Seedream status failed task_id=%s code=%s message=%s", task_id, code, message)
            time.sleep(delay)
            continue
        data = payload.get("data") or {}
        image_url = _seedream_extract_url(data)
        status = _seedream_status_label(data)
        if status in {"success", "finished", "done", "complete", "completed", "1"}:
            if image_url:
                return _keyai_fetch_image(image_url), None
            logger.warning("Seedream reported success but no image url task_id=%s", task_id)
        if status in {"fail", "failed", "failure", "error", "timeout", "cancelled", "-1"}:
            message = (
                data.get("failMsg")
                or data.get("errorMessage")
                or data.get("message")
                or "Seedream task failed"
            )
            return None, message
        time.sleep(delay)
    logger.warning("Seedream task timed out task_id=%s", task_id)
    return None, "Seedream task timed out"


def _keyai_generate_seedream(
    prompt: str,
    aspect_ratio: str,
    input_image: Optional[str],
    *,
    model: str,
) -> Tuple[Optional[str], Optional[str]]:
    if not input_image:
        return None, "Seedream requires a reference image"
    payload = {
        "model": model,
        "input": {
            "prompt": prompt,
            "image_urls": [input_image],
            "aspect_ratio": aspect_ratio or "3:4",
            "quality": "basic",
        },
    }
    try:
        response = httpx.post(
            f"{KEYAI_API_BASE}/api/v1/jobs/createTask",
            headers=_keyai_headers(),
            json=payload,
            timeout=60,
        )
        response.raise_for_status()
        body = response.json()
    except Exception as exc:
        logger.warning("Seedream generation call failed: %s", exc)
        return None, f"Seedream request failed: {exc}"
    code = body.get("code", 200)
    if code != 200:
        msg = body.get("message") or body.get("msg") or "Seedream generation error"
        if code == 401:
            raise KeyAIAuthError(msg)
        logger.warning("Seedream generation error code=%s msg=%s payload=%s", code, msg, body)
        return None, f"Seedream request failed: {msg}"
    task_id = ((body.get("data") or {}).get("taskId") or "").strip()
    if not task_id:
        logger.warning("Seedream generation missing taskId payload=%s", body)
        return None, "Seedream did not provide a task id"
    return _seedream_poll_result(task_id)

def _keyai_generate_flux(
    prompt: str,
    aspect_ratio: str,
    input_image: Optional[str],
    *,
    model: str,
) -> Tuple[Optional[str], Optional[str]]:
    if not model:
        logger.warning("KeyAI image model not configured")
        return None, "KeyAI model not configured"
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
    return _keyai_poll_result(task_id)

def _generate_keyai_body_render(
    prompt: str,
    reference_photo: bytes | None,
    reference_mime: str | None,
) -> Tuple[Optional[str], Optional[str]]:
    configs = _keyai_model_configs()
    if not configs:
        return None, "KeyAI model not configured"
    input_image = None
    if reference_photo:
        input_image = _keyai_upload_reference(reference_photo, reference_mime)
        if not input_image:
            return None, "KeyAI reference upload failed"
    last_error: Optional[str] = None
    for provider, model in configs:
        if provider == "seedream":
            render, error = _keyai_generate_seedream(
                prompt,
                aspect_ratio="3:4",
                input_image=input_image,
                model=model,
            )
        else:
            render, error = _keyai_generate_flux(
                prompt,
                aspect_ratio="3:4",
                input_image=input_image,
                model=model,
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
    target_weight: float | None = None,
    gender: str | None = None,
) -> Tuple[Optional[str], Optional[str]]:
    goal_desc = goal or "recomp"
    context_bits: List[str] = []
    gender_normalized = (gender or "").strip().lower()
    if gender_normalized == "female":
        context_bits.append("identifies as female and prefers feminine curves")
    elif gender_normalized == "male":
        context_bits.append("identifies as male and wants the masculine frame preserved")
    elif gender_normalized == "nonbinary":
        context_bits.append("identifies as non-binary and wants an androgynous presentation")
    base_prompt = (
        f"Illustrate a realistic fitness transformation after {weeks} weeks for someone targeting {goal_desc}. "
        "Flattering lighting, highlight posture improvements and healthier tone. "
        "Enhance the subject's existing body type rather than replacing it—keep their facial structure, proportions, clothing vibe, and skin tone consistent with the supplied reference photo (if reference photo is included). "
        "If the reference presents as feminine, emphasise a graceful, pretty, toned look with feminine curves and bust; if masculine, enhance a handsome, masculine build. Do not change gender."
    )
    if context_bits:
        base_prompt += " The client " + " and ".join(context_bits) + "."
    prompt = base_prompt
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
    keyai_reason: Optional[str] = None
    openai_reason: Optional[str] = None
    for provider in providers:
        if provider == "keyai":
            try:
                render, keyai_error = _generate_keyai_body_render(
                    prompt,
                    reference_photo,
                    reference_mime,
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
            keyai_reason = keyai_error or "KeyAI render unavailable"
            logger.warning(
                "KeyAI body render unavailable goal=%s level=%s weeks=%s reason=%s",
                goal,
                level,
                weeks,
                keyai_reason,
            )
            continue
        if provider == "openai":
            _ai_log_info(
                "OpenAI body render attempt goal=%s level=%s weeks=%s reference=%s",
                goal,
                level,
                weeks,
                bool(reference_photo),
            )
            render = _generate_image(prompt, reference_photo=reference_photo)
            if render:
                if keyai_reason:
                    return render, f"{keyai_reason}. Showing OpenAI fallback preview."
                _ai_log_info("OpenAI body render success goal=%s level=%s weeks=%s", goal, level, weeks)
                return render, None
            openai_reason = "OpenAI render unavailable"
            logger.warning(
                "OpenAI body render unavailable goal=%s level=%s weeks=%s",
                goal,
                level,
                weeks,
            )
    fallback_message = keyai_reason
    if keyai_reason and openai_reason:
        fallback_message = f"{keyai_reason}. {openai_reason}."
    return None, fallback_message


def generate_mind_reset(focus: str, duration: int = 5) -> str:
    """Generate personalized Mind Reset exercises for busy professionals.
    
    Args:
        focus: One of 'stress', 'energy', 'clarity', 'calm'
        duration: Time available in minutes (2, 5, or 10)
    
    Returns:
        Formatted exercise instructions
    """
    system = "You are a mindfulness coach creating practical mental clarity exercises for busy professionals."
    
    focus_prompts = {
        "stress": "stress relief and tension release",
        "energy": "energy boost and mental activation",
        "clarity": "mental clarity and focus enhancement",
        "calm": "calm and balance restoration"
    }
    
    focus_goal = focus_prompts.get(focus, "mental reset")
    duration_mins = max(int(duration or 5), 2)

    user = (
        f"Create a {duration_mins}-minute Mind Reset exercise focused on {focus_goal}. "
        "Target: busy professionals at their desk (no equipment needed, office-friendly). "
        "Start with a one-line title that includes a light emoji. "
        "Then give 4-6 short steps, each on its own line, starting with an emoji + 2-3 word label. "
        "Include breathing techniques, mental exercises, or light desk-friendly movements. "
        "Keep it professional, practical, and instantly actionable."
    )
    
    return health_complete(system, user, source="health_mind_reset")
