"""Helper utilities for desk-style signals and sizing math."""

from __future__ import annotations
from typing import List, Dict
import json
import re

TRACKERS = [
    {"entity": "Arcadia Macro Fund", "move": "Added +45k NVDA shares", "alpha": "+8.4% vs SPX (30d)"},
    {"entity": "Helios Growth Fund", "move": "Trimmed TSLA, rotated into SMCI", "alpha": "+5.1% vs QQQ"},
    {"entity": "Rep. Soto (House)", "move": "Bought MSFT calls before AI R&D vote", "alpha": "+3.3% w/w"},
    {"entity": "Sen. Gillibrand", "move": "Accumulated LLY equity for GLP-1 exposure", "alpha": "+2.1% w/w"},
]


def notable_disclosures(limit: int = 5) -> Dict:
    from app.models import AdminSetting

    entry = AdminSetting.query.filter_by(key="foundation_disclosures").first()
    if entry and entry.value:
        try:
            payload = json.loads(entry.value)
            items = payload.get("items") if isinstance(payload, dict) else None
            if isinstance(items, list) and items:
                return {"enabled": True, "items": items[:limit]}
        except Exception:
            pass
    items = []
    theme_map = {
        "NVDA": "AI infrastructure",
        "SMCI": "AI infrastructure",
        "AVGO": "AI infrastructure",
        "MSFT": "Cloud & AI",
        "TSLA": "EVs & autonomy",
        "LLY": "Healthcare",
    }
    for entry in TRACKERS:
        entity = entry.get("entity", "").strip()
        move = entry.get("move", "")
        tickers = re.findall(r"\b[A-Z]{2,5}\b", move or "")
        tickers = [t for t in tickers if t not in {"AND", "THE", "FOR"}]
        if not tickers:
            continue
        tickers = tickers[:3]
        source_type = "PUBLIC_DISCLOSURE" if entity.startswith(("Rep.", "Sen.")) else "INSTITUTIONAL_13F"
        label = f"Public disclosure: {entity}" if source_type == "PUBLIC_DISCLOSURE" else f"Institutional 13F: {entity}"
        theme = theme_map.get(tickers[0], "Broad market exposure")
        items.append(
            {
                "source_type": source_type,
                "entity": label,
                "theme": theme,
                "tickers": tickers,
                "move": entry.get("move", ""),
                "alpha": entry.get("alpha", ""),
                "reported_period": "Recent filings",
                "delay_note": "Delayed disclosure",
            }
        )
        if len(items) >= limit:
            break
    return {"enabled": bool(items), "items": items}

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
