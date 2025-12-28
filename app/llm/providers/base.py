"""Shared provider interface for LLM routing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ChatRequest:
    messages: list[dict]
    model: Optional[str]
    temperature: float
    timeout: Optional[float]
    source: Optional[str]
    max_tokens: Optional[int] = None
    frequency_penalty: Optional[float] = None
    presence_penalty: Optional[float] = None


class ProviderError(RuntimeError):
    """Raised when an LLM provider call fails."""


class BaseProvider:
    name = "base"

    def chat(self, request: ChatRequest) -> str:
        raise NotImplementedError

    def chat_stream(self, request: ChatRequest):
        yield self.chat(request)
