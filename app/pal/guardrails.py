"""Guardrails for live-data safety in pal-ai-guru."""

from __future__ import annotations

import os
import re
from typing import Optional, Tuple


_LIVE_DATA_PATTERN = re.compile(
    r"\b(current|latest|now|price|quote|after\s*hours|premarket|pre-market|" 
    r"market\s+status|market\s+open|market\s+close|volume|" 
    r"earnings\s+today|breaking\s+news)\b",
    re.IGNORECASE,
)


def is_live_data_request(text: str) -> bool:
    if not text:
        return False
    return bool(_LIVE_DATA_PATTERN.search(text))


def enforce_live_data_mode(
    text: str,
    chosen_provider: str,
    retrieval_provider: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    mode = (os.getenv("CHAT_LIVE_DATA_MODE") or "").strip().lower()
    if mode != "require_retrieval":
        return None, None
    if not is_live_data_request(text):
        return None, None
    if (chosen_provider or "").strip().lower() == "perplexity":
        return None, None
    if retrieval_provider and retrieval_provider.strip().lower() == "perplexity":
        return "perplexity", None
    refusal = (
        "I can't access live market data right now. Please try again soon, "
        "or ask a non-live question I can answer without retrieval."
    )
    return None, refusal
