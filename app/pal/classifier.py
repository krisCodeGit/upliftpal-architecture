"""Lightweight intent classifier for pal-ai-guru routing."""

from __future__ import annotations

import re


_FINANCE_TERMS = [
    "price",
    "prices",
    "quote",
    "quotes",
    "after\\s*hours",
    "premarket",
    "pre-market",
    "market\\s+open",
    "market\\s+close",
    "market\\s+status",
    "market",
    "markets",
    "stock",
    "stocks",
    "equity",
    "equities",
    "holding",
    "holdings",
    "etf",
    "etfs",
    "option",
    "options",
    "futures",
    "forex",
    "fx",
    "bond",
    "bonds",
    "yield",
    "yields",
    "treasury",
    "fed",
    "fomc",
    "rate",
    "rates",
    "cpi",
    "ppi",
    "jobs",
    "unemployment",
    "payrolls",
    "earnings",
    "guidance",
    "sec",
    "10-k",
    "10-q",
    "8-k",
    "ipo",
    "dividend",
    "dividends",
    "split",
    "buyback",
    "volatility",
    "vix",
    "crypto",
    "bitcoin",
    "ethereum",
    "btc",
    "eth",
    "spx",
    "spy",
    "qqq",
    "ndx",
    "dow",
    "nasdaq",
    "russell",
    "s&p",
    "sp\\s*500",
]

_FINANCE_KEYWORDS = re.compile(r"\\b(" + "|".join(_FINANCE_TERMS) + r")\\b", re.IGNORECASE)

_MARKET_INTENT_TERMS = [
    "what's\\s+driving",
    "what\\s+is\\s+driving",
    "why\\s+is\\s+this\\s+moving",
    "why\\s+is\\s+it\\s+moving",
    "what\\s+happened\\s+today",
    "is\\s+this\\s+normal",
    "risk\\s+on",
    "risk\\s+off",
    "macro",
    "sentiment",
    "flows",
    "rotation",
]
_MARKET_INTENT_KEYWORDS = re.compile(r"\\b(" + "|".join(_MARKET_INTENT_TERMS) + r")\\b", re.IGNORECASE)

_NON_FINANCE_TERMS = [
    "workout",
    "exercise",
    "training",
    "fitness",
    "mobility",
    "yoga",
    "stretch",
    "nutrition",
    "meal",
    "macros",
    "calories",
    "sleep",
    "stress",
    "mindfulness",
    "meditation",
    "habit",
    "routine",
    "hydration",
    "steps",
    "settings",
    "account",
    "login",
    "logout",
    "password",
    "support",
    "help",
    "contact",
    "billing",
    "subscription",
]
_NON_FINANCE_KEYWORDS = re.compile(r"\\b(" + "|".join(_NON_FINANCE_TERMS) + r")\\b", re.IGNORECASE)

_TICKER_PATTERN = re.compile(r"\$[A-Z]{1,5}\b|\b[A-Z]{2,5}\b")
_TICKER_SUFFIX_DENYLIST = {"LY", "ING"}
_TICKER_STOPWORDS = {
    "US",
    "USA",
    "NASA",
    "FAQ",
    "AI",
    "IS",
    "ARE",
    "AM",
    "WAS",
    "WERE",
    "BE",
    "THE",
    "THIS",
    "THAT",
    "WHAT",
    "WHEN",
    "WHERE",
    "WHY",
    "HOW",
    "TODAY",
    "FOMO",
    "YOLO",
    "IMO",
    "IDK",
    "LOL",
    "BTW",
    "FYI",
    "ASAP",
}


def _is_ticker_token(token: str) -> bool:
    token = (token or "").strip().upper()
    if not (2 <= len(token) <= 5):
        return False
    if token in _TICKER_STOPWORDS:
        return False
    if any(token.endswith(suffix) for suffix in _TICKER_SUFFIX_DENYLIST):
        return False
    return True


def classify_intent(text: str) -> str:
    if not text:
        return "unclear"
    if _FINANCE_KEYWORDS.search(text) or _MARKET_INTENT_KEYWORDS.search(text):
        return "finance"
    for token in _TICKER_PATTERN.findall(text):
        if _is_ticker_token(str(token)):
            return "finance"
    if _NON_FINANCE_KEYWORDS.search(text):
        return "non_finance"
    return "unclear"


def needs_retrieval(text: str) -> bool:
    return classify_intent(text) == "finance"
