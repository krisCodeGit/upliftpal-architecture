"""Lightweight audit logging helpers for the public architecture app."""

from __future__ import annotations

from flask import current_app

from app import db
from app.models import AuditEvent


def log_audit_event(
    action: str,
    *,
    actor: str | None = None,
    metadata: dict | None = None,
) -> None:
    """Persist a generic audit event when audit logging is enabled."""
    app = current_app._get_current_object()
    if not app.config.get("AUDIT_LOGGING_ENABLED"):
        return
    event = AuditEvent(
        actor=actor,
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
    _prune_events(app, actor=actor, action=action)


def _prune_events(app, *, actor: str | None, action: str) -> None:
    max_events = int(app.config.get("AUDIT_MAX_EVENTS_PER_ACTION") or 0)
    if max_events <= 0 or not actor:
        return
    keep_ids = (
        AuditEvent.query.filter_by(actor=actor, action=action)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .with_entities(AuditEvent.id)
        .limit(max_events)
        .subquery()
    )
    stale = (
        AuditEvent.query.filter(
            AuditEvent.actor == actor,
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
