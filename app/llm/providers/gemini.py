"""Gemini chat provider wrapper."""

from __future__ import annotations

import os
import json
import logging
import time
from typing import Optional

import httpx

from .base import BaseProvider, ChatRequest, ProviderError

logger = logging.getLogger("upliftpal.llm")


DEFAULT_GEMINI_MODEL = "gemini-3-flash-preview"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

_CLIENT = httpx.Client(limits=httpx.Limits(max_keepalive_connections=10, max_connections=20))


def _convert_messages(messages: list[dict]) -> tuple[Optional[str], list[dict]]:
    system_bits = []
    contents = []
    for msg in messages:
        role = (msg.get("role") or "").strip().lower()
        content = msg.get("content")
        if content is None:
            continue
        if isinstance(content, list):
            text = " ".join(
                chunk.get("text", "") for chunk in content if isinstance(chunk, dict) and chunk.get("type") == "text"
            ).strip()
        else:
            text = str(content).strip()
        if not text:
            continue
        if role == "system":
            system_bits.append(text)
            continue
        mapped_role = "user" if role == "user" else "model"
        contents.append({"role": mapped_role, "parts": [{"text": text}]})
    system_text = "\n\n".join(system_bits).strip() if system_bits else None
    return system_text, contents


def _extract_text(payload: dict) -> str:
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    if not parts:
        return ""
    text = parts[0].get("text")
    return text.strip() if isinstance(text, str) else ""


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()

    def chat(self, request: ChatRequest) -> str:
        if not self._api_key:
            raise ProviderError("GEMINI_API_KEY is not configured")
        model = (request.model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL
        system_text, contents = _convert_messages(request.messages)
        if not contents:
            return ""
        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": max(0.0, min(1.0, request.temperature)),
            },
        }
        if system_text:
            payload["system_instruction"] = {"parts": [{"text": system_text}]}
        if request.max_tokens is not None:
            payload["generationConfig"]["maxOutputTokens"] = request.max_tokens
        url = f"{GEMINI_API_BASE}/models/{model}:generateContent?key={self._api_key}"
        last_error: Optional[Exception] = None
        for attempt in range(2):
            start = time.monotonic()
            try:
                response = _CLIENT.post(url, json=payload, timeout=request.timeout or 30)
                response.raise_for_status()
                body = response.json()
                text = _extract_text(body)
                if not text:
                    raise ProviderError("Gemini response was empty")
                duration = time.monotonic() - start
                logger.info(
                    "gemini chat success model=%s duration=%.2fs attempt=%s",
                    model,
                    duration,
                    attempt + 1,
                )
                return text
            except Exception as exc:
                last_error = exc
                logger.warning("gemini chat error model=%s attempt=%s error=%s", model, attempt + 1, exc)
                if attempt == 0:
                    continue
        raise ProviderError(str(last_error) if last_error else "Gemini provider failed")

    def chat_stream(self, request: ChatRequest):
        if not self._api_key:
            raise ProviderError("GEMINI_API_KEY is not configured")
        model = (request.model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL
        system_text, contents = _convert_messages(request.messages)
        if not contents:
            return
        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": max(0.0, min(1.0, request.temperature)),
            },
        }
        if system_text:
            payload["system_instruction"] = {"parts": [{"text": system_text}]}
        if request.max_tokens is not None:
            payload["generationConfig"]["maxOutputTokens"] = request.max_tokens
        url = f"{GEMINI_API_BASE}/models/{model}:streamGenerateContent?key={self._api_key}"
        try:
            with _CLIENT.stream("POST", url, json=payload, timeout=request.timeout or 30) as response:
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
                        payload = json.loads(text_line)
                    except Exception:
                        continue
                    chunk = _extract_text(payload)
                    if not chunk:
                        continue
                    if chunk.startswith(buffer):
                        delta = chunk[len(buffer):]
                    else:
                        delta = chunk
                    buffer = chunk
                    if delta:
                        yield delta
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
