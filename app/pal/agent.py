"""pal-ai-guru orchestrator for chat routing."""

from __future__ import annotations

import os
from typing import Optional

from app.llm import router
from app.llm.providers import ProviderError

from .classifier import classify_intent, needs_retrieval
from .guardrails import enforce_live_data_mode
from .mappings import normalize_mode


def _legacy_provider() -> tuple[str, Optional[str]]:
    provider = (os.getenv("CHAT_DEFAULT_PROVIDER") or "").strip().lower() or "openai"
    model = (os.getenv("CHAT_DEFAULT_MODEL") or "").strip() or None
    return provider, model


def _pal_config_present() -> bool:
    keys = [
        "PAL_ROUTE_FOR_CHAT",
        "CHAT_DEFAULT_PROVIDER",
        "CHAT_DEFAULT_MODEL",
        "CHAT_SECONDARY_PROVIDER",
        "CHAT_SECONDARY_MODEL",
    ]
    return any((os.getenv(key) or "").strip() for key in keys)


def _extract_user_text(messages: list[dict]) -> str:
    for message in reversed(messages):
        if (message.get("role") or "").strip().lower() == "user":
            content = message.get("content")
            if isinstance(content, str):
                return _extract_question_line(content)
            if isinstance(content, list):
                text = " ".join(
                    chunk.get("text", "") for chunk in content if isinstance(chunk, dict) and chunk.get("type") == "text"
                ).strip()
                return _extract_question_line(text)
            return _extract_question_line(str(content))
    return ""


def _extract_question_line(text: str) -> str:
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.lower().startswith("question:"):
            return line.split(":", 1)[1].strip()
    return text.strip()


def pal_ai_guru_chat(
    messages: list[dict],
    *,
    user_id: Optional[str] = None,
    surface: str = "dashboard_pal",
    temperature: float = 0.5,
    source: Optional[str] = None,
) -> str:
    if not _pal_config_present():
        provider, model = _legacy_provider()
        return router.chat(messages, provider, model, temperature=temperature, source=source or surface)

    mode = normalize_mode(os.getenv("PAL_ROUTE_FOR_CHAT"))
    default_provider = (os.getenv("CHAT_DEFAULT_PROVIDER") or "perplexity").strip().lower()
    default_model = (os.getenv("CHAT_DEFAULT_MODEL") or "sonar").strip() or None
    secondary_provider = (os.getenv("CHAT_SECONDARY_PROVIDER") or "gemini").strip().lower()
    secondary_model = (os.getenv("CHAT_SECONDARY_MODEL") or os.getenv("GEMINI_MODEL") or "").strip() or None

    if mode == "perplexity_only":
        chosen_provider = default_provider
        chosen_model = default_model
    elif mode == "gemini_only":
        chosen_provider = secondary_provider
        chosen_model = secondary_model
    else:
        user_text = _extract_user_text(messages)
        intent = classify_intent(user_text)
        if intent == "finance":
            chosen_provider = default_provider
            chosen_model = default_model
        elif intent in {"non_finance", "unclear"}:
            chosen_provider = secondary_provider
            chosen_model = secondary_model
        else:
            chosen_provider = default_provider
            chosen_model = default_model

    user_text = _extract_user_text(messages)
    override_provider, refusal = enforce_live_data_mode(user_text, chosen_provider, default_provider)
    if refusal:
        return refusal
    if override_provider:
        chosen_provider = override_provider
        chosen_model = default_model

    fallback = {"provider": "openai", "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini")}
    try:
        return router.chat(
            messages,
            chosen_provider,
            chosen_model,
            temperature=temperature,
            source=source or surface,
            fallback=fallback,
        )
    except ProviderError:
        return router.chat(
            messages,
            fallback.get("provider"),
            fallback.get("model"),
            temperature=temperature,
            source=source or surface,
        )


def pal_ai_guru_chat_stream(
    messages: list[dict],
    *,
    user_id: Optional[str] = None,
    surface: str = "dashboard_pal",
    temperature: float = 0.5,
    source: Optional[str] = None,
):
    if not _pal_config_present():
        provider, model = _legacy_provider()
        yield from router.chat_stream(messages, provider, model, temperature=temperature, source=source or surface)
        return

    mode = normalize_mode(os.getenv("PAL_ROUTE_FOR_CHAT"))
    default_provider = (os.getenv("CHAT_DEFAULT_PROVIDER") or "perplexity").strip().lower()
    default_model = (os.getenv("CHAT_DEFAULT_MODEL") or "sonar").strip() or None
    secondary_provider = (os.getenv("CHAT_SECONDARY_PROVIDER") or "gemini").strip().lower()
    secondary_model = (os.getenv("CHAT_SECONDARY_MODEL") or os.getenv("GEMINI_MODEL") or "").strip() or None

    if mode == "perplexity_only":
        chosen_provider = default_provider
        chosen_model = default_model
    elif mode == "gemini_only":
        chosen_provider = secondary_provider
        chosen_model = secondary_model
    else:
        user_text = _extract_user_text(messages)
        if needs_retrieval(user_text):
            chosen_provider = default_provider
            chosen_model = default_model
        else:
            chosen_provider = secondary_provider
            chosen_model = secondary_model

    user_text = _extract_user_text(messages)
    override_provider, refusal = enforce_live_data_mode(user_text, chosen_provider, default_provider)
    if refusal:
        yield refusal
        return
    if override_provider:
        chosen_provider = override_provider
        chosen_model = default_model

    fallback = {"provider": "openai", "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini")}
    yield from router.chat_stream(
        messages,
        chosen_provider,
        chosen_model,
        temperature=temperature,
        source=source or surface,
        fallback=fallback,
    )
