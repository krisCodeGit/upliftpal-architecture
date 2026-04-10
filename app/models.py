"""Sanitized database models for the public reference service."""

from __future__ import annotations

from datetime import datetime

from app import db


class AuditEvent(db.Model):
    """Generic audit record used to demonstrate persistence and retention."""

    __tablename__ = "audit_events"

    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(64))
    action = db.Column(db.String(128), nullable=False)
    details = db.Column(db.JSON, default=dict, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
