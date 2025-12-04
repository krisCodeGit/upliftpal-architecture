"""Lightweight in-memory cache for short-lived chat context."""

from __future__ import annotations

from collections import deque
from threading import Lock
from typing import Deque, Dict, List

ChatTurn = Dict[str, str]

_history: Dict[str, Deque[ChatTurn]] = {}
_lock = Lock()


def get_turns(key: str) -> List[ChatTurn]:
    """Return a shallow copy of the cached turns for the given session key."""
    if not key:
        return []
    with _lock:
        turns = _history.get(key)
        if not turns:
            return []
        return [dict(turn) for turn in turns]


def append_turn(key: str, user_text: str, assistant_text: str, *, limit: int) -> None:
    """Persist the latest user/assistant exchange, respecting the configured limit."""
    if not key or limit <= 0:
        return
    cleaned_user = (user_text or "").strip()
    cleaned_reply = (assistant_text or "").strip()
    if not cleaned_user and not cleaned_reply:
        return
    with _lock:
        queue = _history.get(key)
        if queue is None or queue.maxlen != limit:
            existing = list(queue) if queue else []
            queue = deque(existing, maxlen=limit)
            _history[key] = queue
        queue.append({"user": cleaned_user, "assistant": cleaned_reply})


def clear(key: str) -> None:
    if not key:
        return
    with _lock:
        _history.pop(key, None)
