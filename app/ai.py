"""Agentic AI helpers for wealth + health intelligence."""

from __future__ import annotations
import os
import base64
from typing import List, Optional
from openai import OpenAI

def _client():
    api_key = os.getenv("OPENAI_API_KEY")
    return OpenAI(api_key=api_key)

def _supports_temperature(model: str) -> bool:
    return model not in {"gpt-5o-nano", "gpt-5-nano", "gpt-5-mini"}

def complete(system: str, user: str, model: str | None = None, temperature: float = 0.4) -> str:
    model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    try:
        client = _client()
        kwargs = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if _supports_temperature(model):
            kwargs["temperature"] = temperature
        res = client.chat.completions.create(**kwargs)
        return res.choices[0].message.content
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

def generate_workout(goal: str, level: str) -> str:
    system = "You are a certified trainer creating safe, efficient workouts."
    user = f"Create a 30–40 minute workout for goal={goal}, level={level}. Include warmup, main sets, cooldown."
    return complete(system, user)

def analyze_meal(description: str) -> str:
    system = "Estimate macros (protein, carbs, fats) and calories."
    user = f"Estimate macros and calories for: {description}. Output in a small table."
    return complete(system, user)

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

def generate_meal_render(description: str) -> Optional[str]:
    prompt = (
        "Editorial food photo, cinematic light, top-down: "
        f"{description}. Emphasize macro-friendly plating with clean background."
    )
    return _generate_image(prompt)

def generate_body_render(goal: str, level: str, weeks: int) -> Optional[str]:
    prompt = (
        f"Illustrate a realistic fitness transformation after {weeks} weeks for someone targeting {goal} at a {level} level. "
        "Soft lighting, studio background, highlight muscle tone and posture improvements."
    )
    return _generate_image(prompt)
