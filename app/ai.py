"""Agentic AI helpers for wealth + health intelligence."""

from __future__ import annotations
import os
import base64
import logging
import time
from typing import List, Optional
from openai import OpenAI

logger = logging.getLogger("upliftpal.ai")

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

def _chat(messages, *, model: str | None = None, temperature: float | None = 0.4) -> str:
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
        logger.info("chat attempt model=%s snippet=\"%s\"", candidate, snippet)
        try:
            client = _client()
            kwargs = {"model": candidate, "messages": messages}
            if temperature is not None and _supports_temperature(candidate):
                kwargs["temperature"] = temperature
            res = client.chat.completions.create(**kwargs)
            duration = time.monotonic() - start
            logger.info("chat success model=%s duration=%.2fs", candidate, duration)
            return res.choices[0].message.content
        except Exception as err:
            duration = time.monotonic() - start
            last_error = err
            err_text = str(err).lower()
            invalid_model = "invalid model" in err_text or "model not found" in err_text
            transient = "502" in err_text or "gateway" in err_text or "timeout" in err_text
            logger.warning("chat error model=%s duration=%.2fs error=%s", candidate, duration, err)
            # Try the next model if we have not exhausted options yet.
            if candidate != fallback and (invalid_model or transient):
                continue
            break
    if last_error:
        raise last_error
    raise RuntimeError("No OpenAI model available")

def complete(system: str, user: str, model: str | None = None, temperature: float = 0.4) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        return _chat(messages, model=model, temperature=temperature)
    except Exception as e:
        return f"[AI error: {e}]"

def generate_trade_ideas(tickers: List[str]) -> str:
    system = (
        "You are a prop-desk trader writing an actionable 0DTE cheat sheet. "
        "Respond ONLY with a JSON array (no code fences, no prose). "
        "Use straight double quotes and fill in realistic levels if unknown."
    )
    template = (
        '["ticker","bias","levels","momentum","risk"] format:\n'
        '{'
        '"ticker":"SPY",'
        '"bias":"bullish",'
        '"levels":["PH/PL 522/515","R1/S1 524/513","VWAP 519"],'
        '"momentum":"Above VWAP + strong volume = long | Below = short",'
        '"risk":"Long stop 517 / target 526; Short stop 521 / target 512"'
        '}'
    )
    user = f"{template}\nSymbols: {', '.join(tickers[:5])}"
    return complete(system, user)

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
    return complete(system, user, temperature=0.2)

def generate_workout(goal: str, level: str) -> str:
    system = "You are a certified trainer creating safe, efficient workouts."
    user = f"Create a 30–40 minute workout for goal={goal}, level={level}. Include warmup, main sets, cooldown."
    return complete(system, user)

def analyze_meal(description: str, photo: Optional[bytes] = None, photo_mime: Optional[str] = None) -> str:
    system = "Estimate macros (protein, carbs, fats) and calories."
    user_text = f"Estimate macros and calories for: {description}. Output in a small table."

    if not photo:
        return complete(system, user_text)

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

def summarize_market_sentiment(tickers: List[str]) -> str:
    focus = ", ".join(tickers)
    system = (
        "You are an equity desk strategist writing a quick tape read. "
        "Write 2-3 short sentences, each separated by a newline. "
        "Line 1 = overall tone. Line 2 = key catalysts. Line 3 (optional) = watchouts. "
        "Plain language, no long paragraphs."
    )
    user = f"Symbols: {focus}. Deliver the tape read."
    return complete(system, user, temperature=0.2)

def transformation_preview(goal: str, level: str, weeks: int = 8) -> str:
    system = "You are a transformation coach. Speak with encouragement and clarity."
    user = (
        f"Draft a visual body transformation preview for someone focused on {goal} at a {level} fitness level over {weeks} weeks. "
        "Mention physique cues, energy, and measurable changes."
    )
    return complete(system, user, temperature=0.5)

def _generate_image(prompt: str) -> Optional[str]:
    model = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1")
    try:
        client = _client()
        response = client.images.generate(
            model=model,
            prompt=prompt,
            size=os.getenv("OPENAI_IMAGE_SIZE", "1024x1024"),
        )
        return response.data[0].b64_json
    except Exception as e:
        print(f"[image-generation-error] model={model} prompt={prompt[:60]}... error={e}")
        return None

def generate_body_render(goal: str, level: str, weeks: int) -> Optional[str]:
    prompt = (
        f"Illustrate a realistic fitness transformation after {weeks} weeks for someone targeting {goal} at a {level} level. "
        "Soft lighting, studio background, highlight muscle tone and posture improvements."
    )
    return _generate_image(prompt)
