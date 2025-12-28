"""Shared mapping helpers for pal-ai-guru routing."""

from __future__ import annotations


ROUTING_MODES = {"smart", "perplexity_only", "gemini_only"}


def normalize_mode(value: str | None) -> str:
    mode = (value or "").strip().lower()
    return mode if mode in ROUTING_MODES else "smart"
