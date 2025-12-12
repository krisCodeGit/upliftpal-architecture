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
    user_id = getattr(user, "id", None)
    event = AuditEvent(
        user_id=user_id,
        action=action,
        details=(metadata or {}),
    )
    db.session.add(event)
    try:
        db.session.commit()
    except Exception as exc:  # pragma: no cover - best-effort logging
        db.session.rollback()
        app.logger.warning("audit log failed action=%s error=%s", action, exc)
        return
    _prune_events(app, user_id=user_id, action=action)


def _prune_events(app, *, user_id: int | None, action: str) -> None:
    max_events = int(app.config.get("AUDIT_MAX_EVENTS_PER_ACTION") or 0)
    if max_events <= 0 or not user_id:
        return
    keep_ids = (
        AuditEvent.query.filter_by(user_id=user_id, action=action)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .with_entities(AuditEvent.id)
        .limit(max_events)
        .subquery()
    )
    stale = (
        AuditEvent.query.filter(
            AuditEvent.user_id == user_id,
            AuditEvent.action == action,
            AuditEvent.id.notin_(keep_ids),
        )
        .all()
    )
    if not stale:
        return
    for event in stale:
        db.session.delete(event)
    try:
        db.session.commit()
    except Exception as exc:  # pragma: no cover
        db.session.rollback()
        app.logger.warning("audit prune failed action=%s error=%s", action, exc)
