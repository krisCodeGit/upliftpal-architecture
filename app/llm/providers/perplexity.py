"""Perplexity chat provider wrapper."""

from __future__ import annotations

import os
import logging
import time
from typing import Optional

import httpx
import json

from .base import BaseProvider, ChatRequest, ProviderError

logger = logging.getLogger("upliftpal.llm")


PERPLEXITY_API_URL = os.getenv("PERPLEXITY_API_URL", "https://api.perplexity.ai/chat/completions")

_CLIENT = httpx.Client(limits=httpx.Limits(max_keepalive_connections=10, max_connections=20))


def _perplexity_headers() -> dict[str, str]:
    api_key = os.getenv("PERPLEXITY_API_KEY", "").strip()
    if not api_key:
        raise ProviderError("PERPLEXITY_API_KEY is not configured")
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _extract_text(payload: dict) -> str:
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content", "")
    if isinstance(content, list):
        chunks = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                chunks.append(part.get("text", ""))
        content = " ".join(chunks)
    if not isinstance(content, str):
        content = str(content)
    return content.strip()


def _dispatch(payload: dict, timeout: Optional[float]) -> dict:
    start = time.monotonic()
    response = _CLIENT.post(PERPLEXITY_API_URL, headers=_perplexity_headers(), json=payload, timeout=timeout or 30)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        body = ""
        try:
            body = response.text[:1000]
        except Exception:
            body = ""
        logger.warning(
            "perplexity request failed status=%s body=%s",
            response.status_code,
            body,
        )
        raise ProviderError(str(exc)) from exc
    duration = time.monotonic() - start
    logger.info("perplexity chat success model=%s duration=%.2fs", payload.get("model"), duration)
    return response.json()


class PerplexityProvider(BaseProvider):
    name = "perplexity"

    def chat(self, request: ChatRequest) -> str:
        if not request.messages:
            return ""
        model = (request.model or os.getenv("CHAT_DEFAULT_MODEL", "sonar")).strip() or "sonar"
        payload = {
            "model": model,
            "messages": request.messages,
            "temperature": max(0.0, min(1.0, request.temperature)),
            "return_citations": True,
            "top_p": 0.9,
            "max_tokens": 400,
        }
        first_payload = {**payload, "search_recency_filter": "day"}
        body = None
        try:
            body = _dispatch(first_payload, request.timeout)
        except ProviderError as exc:
            err_text = str(exc).lower()
            if "400" in err_text or "422" in err_text:
                body = _dispatch(payload, request.timeout)
            else:
                raise
        text = _extract_text(body or {})
        if not text:
            raise ProviderError("Perplexity response was empty")
        return text

    def chat_stream(self, request: ChatRequest):
        if not request.messages:
            return
        model = (request.model or os.getenv("CHAT_DEFAULT_MODEL", "sonar")).strip() or "sonar"
        payload = {
            "model": model,
            "messages": request.messages,
            "temperature": max(0.0, min(1.0, request.temperature)),
            "return_citations": True,
            "top_p": 0.9,
            "max_tokens": 400,
            "stream": True,
        }
        try:
            with _CLIENT.stream(
                "POST",
                PERPLEXITY_API_URL,
                headers=_perplexity_headers(),
                json=payload,
                timeout=request.timeout or 45,
            ) as response:
                response.raise_for_status()
                buffer = ""
                for line in response.iter_lines():
                    if not line:
                        continue
                    if isinstance(line, bytes):
                        text_line = line.decode("utf-8", errors="ignore").strip()
                    else:
                        text_line = str(line).strip()
                    if text_line.startswith("data:"):
                        text_line = text_line.split("data:", 1)[1].strip()
                    if text_line in {"[DONE]", "DONE"}:
                        break
                    try:
                        data = json.loads(text_line)
                    except Exception:
                        continue
                    chunk = ""
                    choices = data.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content")
                        if delta:
                            chunk = delta
                        elif choices[0].get("message"):
                            chunk = choices[0]["message"].get("content", "") or ""
                    if not chunk:
                        continue
                    if chunk.startswith(buffer):
                        delta_text = chunk[len(buffer):]
                    else:
                        delta_text = chunk
                    buffer = chunk
                    if delta_text:
                        yield delta_text
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
