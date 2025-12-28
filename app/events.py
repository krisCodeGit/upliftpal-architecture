"""Event pruning helpers."""

from datetime import datetime, timedelta

from flask import current_app

from app import db
from app.models import Event, EventRSVP, EventReport


def prune_old_events() -> dict[str, int]:
    app = current_app._get_current_object()
    cutoff_days = int(app.config.get("EVENTS_PRUNE_DAYS", 60))
    official_days = int(app.config.get("EVENTS_PRUNE_OFFICIAL_DAYS", 180))
    cutoff = datetime.utcnow() - timedelta(days=cutoff_days)
    official_cutoff = datetime.utcnow() - timedelta(days=official_days)

    stale_events = (
        Event.query.filter(Event.starts_at < cutoff, Event.is_official.is_(False)).all()
    )
    stale_official = Event.query.filter(Event.starts_at < official_cutoff, Event.is_official.is_(True)).all()
    to_delete = {event.id for event in stale_events + stale_official}
    if not to_delete:
        return {"events": 0, "rsvps": 0, "reports": 0}

    rsvp_count = EventRSVP.query.filter(EventRSVP.event_id.in_(to_delete)).delete(synchronize_session=False)
    report_count = EventReport.query.filter(EventReport.event_id.in_(to_delete)).delete(synchronize_session=False)
    event_count = Event.query.filter(Event.id.in_(to_delete)).delete(synchronize_session=False)
    db.session.commit()
    app.logger.info("pruned events=%s rsvps=%s reports=%s", event_count, rsvp_count, report_count)
    return {"events": event_count or 0, "rsvps": rsvp_count or 0, "reports": report_count or 0}
