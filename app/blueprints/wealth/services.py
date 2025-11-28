"""Helper utilities for desk-style signals, sentiment, and sizing math."""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict
import statistics as stats

@dataclass
class Level:
    ticker: str
    support: float
    resistance: float

SENTIMENT_NOTES = {
    "Bullish": "Risk-on flows into AI and growth.",
    "Cautious": "Chop expected until next macro print.",
    "Bearish": "Defensive flows leading as tech pauses.",
}

TRACKERS = [
    {"entity": "Arcadia Macro Fund", "move": "Added +45k NVDA shares", "alpha": "+8.4% vs SPX (30d)"},
    {"entity": "Helios Growth Fund", "move": "Trimmed TSLA, rotated into SMCI", "alpha": "+5.1% vs QQQ"},
    {"entity": "Rep. Soto (House)", "move": "Bought MSFT calls before AI R&D vote", "alpha": "+3.3% w/w"},
    {"entity": "Sen. Gillibrand", "move": "Accumulated LLY equity for GLP-1 exposure", "alpha": "+2.1% w/w"},
]

def naive_levels(prices: List[float]) -> tuple[float, float]:
    if not prices:
        return (0.0, 0.0)
    avg = sum(prices) / len(prices)
    std = stats.pstdev(prices) if len(prices) > 1 else 0.5
    return (round(avg - std, 2), round(avg + std, 2))

def vwap(price_volume: List[tuple[float, float]]) -> float:
    if not price_volume:
        return 0.0
    numer = sum(p*v for p,v in price_volume)
    denom = sum(v for _,v in price_volume) or 1.0
    return round(numer/denom, 2)

def _score_for(ticker: str) -> float:
    base = sum(ord(c) for c in ticker.upper())
    return round(40 + (base % 55), 1)

def market_sentiment_snapshot(tickers: List[str]) -> Dict:
    clean = [t.strip().upper() for t in tickers if t.strip()]
    if not clean:
        clean = ["SPY", "QQQ"]
    entries = []
    for t in clean:
        score = _score_for(t)
        if score >= 70:
            bias = "Bullish"
        elif score >= 55:
            bias = "Cautious"
        else:
            bias = "Bearish"
        entries.append({
            "ticker": t,
            "score": score,
            "bias": bias,
            "note": SENTIMENT_NOTES[bias],
        })
    avg = sum(item["score"] for item in entries) / len(entries)
    tone = "risk-on" if avg >= 65 else "balanced" if avg >= 55 else "risk-off"
    summary = f"Desk tone: {tone}. Watching {', '.join(item['ticker'] for item in entries)}."
    bias_counts = {
        "Bullish": len([e for e in entries if e["bias"] == "Bullish"]),
        "Cautious": len([e for e in entries if e["bias"] == "Cautious"]),
        "Bearish": len([e for e in entries if e["bias"] == "Bearish"]),
    }
    return {
        "summary": summary,
        "tone": tone,
        "avg_score": round(avg, 1),
        "bias_counts": bias_counts,
        "entries": entries,
    }

def hedge_congress_activity(limit: int = 4) -> List[Dict]:
    return TRACKERS[:limit]

def position_sizing_advice(capital: float, support: float, resistance: float, risk_pct: float = 0.02) -> Dict:
    if not capital or not resistance or resistance <= support:
        return {
            "capital": capital,
            "risk_per_trade": 0,
            "entry": 0,
            "stop": 0,
            "target": 0,
            "position_size": 0,
            "risk_pct": round(risk_pct * 100, 1),
            "r_multiple": 0,
        }
    entry = round((support + resistance) / 2, 2)
    stop = round(support * 0.99, 2)
    target = round(resistance * 1.01, 2)
    risk_per_trade = round(capital * risk_pct, 2)
    per_share_risk = max(entry - stop, 0.01)
    size = int(risk_per_trade / per_share_risk)
    reward = max(target - entry, 0.01)
    r_multiple = round(reward / per_share_risk, 2)
    return {
        "capital": round(capital, 2),
        "risk_per_trade": risk_per_trade,
        "entry": entry,
        "stop": stop,
        "target": target,
        "position_size": size,
        "risk_pct": round(risk_pct * 100, 2),
        "r_multiple": r_multiple,
    }

def price_levels_for_watchlist(tickers: List[str]) -> List[Dict]:
    levels = []
    for t in tickers:
        code = sum(ord(c) for c in t.upper())
        base = 90 + (code % 160)
        swing = (code % 7) + 1
        support = round(base - swing * 1.7, 2)
        resistance = round(base + swing * 1.9, 2)
        bias = "Bullish" if code % 3 == 0 else "Neutral" if code % 3 == 1 else "Cautious"
        levels.append({
            "ticker": t,
            "support": support,
            "resistance": resistance,
            "bias": bias,
        })
    return levels
