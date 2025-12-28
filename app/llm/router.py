"""Provider router for chat completions."""

from __future__ import annotations

import os
import time
import logging
from typing import Optional

from .providers import ChatRequest, ProviderError, GeminiProvider, OpenAIProvider, PerplexityProvider

logger = logging.getLogger("upliftpal.llm")


_PROVIDER_MAP = {
    "openai": OpenAIProvider,
    "perplexity": PerplexityProvider,
    "gemini": GeminiProvider,
}


def _debug_enabled() -> bool:
    value = os.getenv("PAL_AI_ROUTE_DEBUG", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _normalize_provider(provider: Optional[str]) -> str:
    return (provider or "").strip().lower() or "openai"


def _get_provider(provider: str):
    key = _normalize_provider(provider)
    provider_cls = _PROVIDER_MAP.get(key)
    if not provider_cls:
        raise ProviderError(f"Unknown provider: {provider}")
    return provider_cls()


def chat(
    messages: list[dict],
    provider: Optional[str],
    model: Optional[str],
    *,
    temperature: float = 0.3,
    source: Optional[str] = None,
    timeout: Optional[float] = None,
    fallback: Optional[dict] = None,
    max_tokens: Optional[int] = None,
    frequency_penalty: Optional[float] = None,
    presence_penalty: Optional[float] = None,
) -> str:
    primary_provider = _normalize_provider(provider)
    request = ChatRequest(
        messages=messages,
        model=model,
        temperature=temperature,
        timeout=timeout,
        source=source,
        max_tokens=max_tokens,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
    )
    start = time.monotonic()
    try:
        result = _get_provider(primary_provider).chat(request)
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=primary latency_ms=%s",
                primary_provider,
                model,
                int((time.monotonic() - start) * 1000),
            )
        return result
    except ProviderError as exc:
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=primary_error error=%s",
                primary_provider,
                model,
                exc,
            )
        if not fallback:
            raise
        fallback_provider = _normalize_provider(fallback.get("provider"))
        fallback_model = fallback.get("model")
        fallback_request = ChatRequest(
            messages=messages,
            model=fallback_model,
            temperature=temperature,
            timeout=timeout,
            source=source,
            max_tokens=max_tokens,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
        )
        result = _get_provider(fallback_provider).chat(fallback_request)
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=fallback latency_ms=%s",
                fallback_provider,
                fallback_model,
                int((time.monotonic() - start) * 1000),
            )
        return result


def chat_stream(
    messages: list[dict],
    provider: Optional[str],
    model: Optional[str],
    *,
    temperature: float = 0.3,
    source: Optional[str] = None,
    timeout: Optional[float] = None,
    fallback: Optional[dict] = None,
    max_tokens: Optional[int] = None,
    frequency_penalty: Optional[float] = None,
    presence_penalty: Optional[float] = None,
):
    primary_provider = _normalize_provider(provider)
    request = ChatRequest(
        messages=messages,
        model=model,
        temperature=temperature,
        timeout=timeout,
        source=source,
        max_tokens=max_tokens,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
    )
    start = time.monotonic()
    try:
        for chunk in _get_provider(primary_provider).chat_stream(request):
            yield chunk
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=primary_stream latency_ms=%s",
                primary_provider,
                model,
                int((time.monotonic() - start) * 1000),
            )
        return
    except ProviderError as exc:
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=primary_stream_error error=%s",
                primary_provider,
                model,
                exc,
            )
        if not fallback:
            raise
        fallback_provider = _normalize_provider(fallback.get("provider"))
        fallback_model = fallback.get("model")
        fallback_request = ChatRequest(
            messages=messages,
            model=fallback_model,
            temperature=temperature,
            timeout=timeout,
            source=source,
            max_tokens=max_tokens,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
        )
        for chunk in _get_provider(fallback_provider).chat_stream(fallback_request):
            yield chunk
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=fallback_stream latency_ms=%s",
                fallback_provider,
                fallback_model,
                int((time.monotonic() - start) * 1000),
            )
    except ProviderError as exc:
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=primary_error error=%s",
                primary_provider,
                model,
                exc,
            )
        if not fallback:
            raise
        fallback_provider = _normalize_provider(fallback.get("provider"))
        fallback_model = fallback.get("model")
        fallback_request = ChatRequest(
            messages=messages,
            model=fallback_model,
            temperature=temperature,
            timeout=timeout,
            source=source,
            max_tokens=max_tokens,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
        )
        result = _get_provider(fallback_provider).chat(fallback_request)
        if _debug_enabled():
            logger.info(
                "pal router provider=%s model=%s reason=fallback latency_ms=%s",
                fallback_provider,
                fallback_model,
                int((time.monotonic() - start) * 1000),
            )
        return result
