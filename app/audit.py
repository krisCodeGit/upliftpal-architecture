"""Lightweight audit logging helpers."""

from __future__ import annotations

from flask import current_app

from app import db
from app.models import AuditEvent


def log_audit_event(action: str, *, user=None, metadata: dict | None = None) -> None:
    """Persist an audit event in the database when AUDIT logging is enabled."""
    app = current_app._get_current_object()
    if not app.config.get("AUDIT_LOGGING_ENABLED"):
        return
    event = AuditEvent(
        user_id=getattr(user, "id", None),
        action=action,
        details=(metadata or {}),
    )
    db.session.add(event)
    try:
        db.session.commit()
    except Exception as exc:  # pragma: no cover - best-effort logging
        db.session.rollback()
        app.logger.warning("audit log failed action=%s error=%s", action, exc)
