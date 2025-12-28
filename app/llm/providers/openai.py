"""OpenAI chat provider wrapper."""

from __future__ import annotations

import os
import time
import logging
from typing import Optional

from openai import OpenAI

from .base import BaseProvider, ChatRequest, ProviderError

logger = logging.getLogger("upliftpal.llm")


def _supports_temperature(model: str) -> bool:
    return model not in {"gpt-5o-nano", "gpt-5-nano", "gpt-5-mini"}


def _extract_snippet(messages: list[dict]) -> str:
    if not messages:
        return ""
    content = messages[-1].get("content", "")
    if isinstance(content, str):
        snippet = content
    elif isinstance(content, list):
        snippet = " ".join(
            chunk.get("text", "") for chunk in content if isinstance(chunk, dict) and chunk.get("type") == "text"
        )
    else:
        snippet = str(content)
    return snippet.replace("\n", " ").strip()[:160]


class OpenAIProvider(BaseProvider):
    name = "openai"

    def __init__(self, api_key: Optional[str] = None) -> None:
        key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY")
        self._client = OpenAI(api_key=key)

    def chat(self, request: ChatRequest) -> str:
        primary = (request.model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")).strip() or "gpt-4o-mini"
        fallback = (os.getenv("OPENAI_FALLBACK_MODEL", "") or "").strip()
        tried = set()
        last_error: Optional[Exception] = None
        snippet = _extract_snippet(request.messages)
        for candidate in filter(None, [primary, fallback]):
            if candidate in tried:
                continue
            tried.add(candidate)
            start = time.monotonic()
            try:
                kwargs = {"model": candidate, "messages": request.messages}
                if request.temperature is not None and _supports_temperature(candidate):
                    kwargs["temperature"] = request.temperature
                if request.max_tokens is not None:
                    kwargs["max_tokens"] = request.max_tokens
                if request.frequency_penalty is not None:
                    kwargs["frequency_penalty"] = request.frequency_penalty
                if request.presence_penalty is not None:
                    kwargs["presence_penalty"] = request.presence_penalty
                if request.timeout is not None:
                    kwargs["timeout"] = request.timeout
                response = self._client.chat.completions.create(**kwargs)
                duration = time.monotonic() - start
                reply = response.choices[0].message.content
                logger.info(
                    "openai chat success model=%s source=%s duration=%.2fs snippet=\"%s\"",
                    candidate,
                    request.source or "unknown",
                    duration,
                    snippet,
                )
                return reply
            except Exception as exc:
                duration = time.monotonic() - start
                last_error = exc
                err_text = str(exc).lower()
                invalid_model = "invalid model" in err_text or "model not found" in err_text
                transient = "502" in err_text or "gateway" in err_text or "timeout" in err_text
                logger.warning(
                    "openai chat error model=%s source=%s duration=%.2fs error=%s",
                    candidate,
                    request.source or "unknown",
                    duration,
                    exc,
                )
                if candidate != fallback and (invalid_model or transient):
                    continue
                break
        if last_error:
            raise ProviderError(str(last_error))
        raise ProviderError("OpenAI provider failed without response")
