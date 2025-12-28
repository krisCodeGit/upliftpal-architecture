"""Events API routes for RSVP updates."""

from flask import request, jsonify
from flask_login import login_required, current_user

from app import db
from app.models import Event, EventRSVP
from . import events_api_bp


@events_api_bp.route("/events/<int:event_id>/rsvp", methods=["POST"])
@login_required
def rsvp_event(event_id: int):
    payload = request.get_json(silent=True) or {}
    status = (payload.get("status") or "").strip().lower()
    if status not in {"going", "interested", "cancelled"}:
        return jsonify({"error": "Invalid RSVP status"}), 400
    event = Event.query.get_or_404(event_id)
    if event.status != "published":
        return jsonify({"error": "Event is not published"}), 403
    rsvp = EventRSVP.query.filter_by(event_id=event_id, user_id=current_user.id).first()
    if not rsvp:
        rsvp = EventRSVP(event_id=event_id, user_id=current_user.id, status=status)
        db.session.add(rsvp)
    else:
        rsvp.status = status
    db.session.commit()
    going_count = EventRSVP.query.filter_by(event_id=event_id, status="going").count()
    interested_count = EventRSVP.query.filter_by(event_id=event_id, status="interested").count()
    return jsonify(
        {
            "status": rsvp.status,
            "going_count": going_count,
            "interested_count": interested_count,
        }
    )
