"""Vitality Signal engine — computation, lazy sync, and declaration copy bank."""

from __future__ import annotations

import logging
import random
import threading
from datetime import date, datetime, timedelta

logger = logging.getLogger("upliftpal.wearables")

# Lock to prevent multiple background syncs for the same user at the same time.
# Keyed by user_id; lightweight since gunicorn workers are separate processes
# and this only guards within a single worker.
_sync_locks: dict[int, threading.Lock] = {}
_sync_locks_guard = threading.Lock()

# ── Vitality Signal Computation ──────────────────────────────────────────

TIERS = [
    (85, "peak", "Peak Execution"),
    (65, "steady", "Steady State"),
    (40, "recovery", "Controlled Mode"),
    (0, "conserve", "Guard Mode"),
]


def compute_vitality_signal(
    readiness: int,
    sleep: int,
    hrv_balance: int,
    stress_high_pct: float,
) -> tuple:
    """Compute the composite Vitality Signal.

    Args:
        readiness: 0-100 readiness score
        sleep: 0-100 sleep score
        hrv_balance: 0-100 HRV balance contributor
        stress_high_pct: 0-1.0 stress high percentage (inverted for scoring)

    Returns: (vitality_score: int, tier: str, edge_state: str)
    """
    readiness = readiness or 0
    sleep = sleep or 0
    hrv_balance = hrv_balance or 0
    stress_high_pct = stress_high_pct or 0

    stress_inverted = max(0, 100 - (stress_high_pct * 100))
    score = int(
        min(100, max(0, (
            0.40 * readiness
            + 0.30 * sleep
            + 0.20 * hrv_balance
            + 0.10 * stress_inverted
        )))
    )
    for threshold, tier, edge_state in TIERS:
        if score >= threshold:
            return score, tier, edge_state
    return score, "conserve", "Guard Mode"


# ── Declaration Copy Bank ────────────────────────────────────────────────

DECLARATIONS = {
    "Peak Execution": {
        "headlines": [
            "This is a high-performance day.\nDon\u2019t waste it.",
            "You\u2019re primed.\nMake the moves you\u2019ve been planning.",
            "Peak day.\nEverything you\u2019ve prepared for \u2014 today.",
            "Your body says go.\nTrust it.",
        ],
        "supporting": [
            "High readiness, sharp mind. Lean into the hard stuff today.",
            "This is when the best decisions get made. Tackle what matters.",
            "Your energy is rare today. Aim it at your biggest priority.",
            "The edge is yours. Make it count.",
        ],
    },
    "Steady State": {
        "headlines": [
            "You\u2019re in good form.\nSolid day ahead.",
            "Steady and reliable.\nTrust your process.",
            "Good baseline.\nStay the course.",
            "You\u2019re dialed in.\nKeep building.",
        ],
        "supporting": [
            "Not a peak day, not a low day \u2014 the sweet spot for steady progress.",
            "Consistency wins. Show up, do the work, trust the process.",
            "Your foundation is solid. Build on it \u2014 one step at a time.",
            "Good days like this compound. Stay with it.",
        ],
    },
    "Controlled Mode": {
        "headlines": [
            "Today\u2019s edge is patience.",
            "Your body is recovering.\nGive it what it needs.",
            "Controlled day.\nLess is more today.",
            "Recovery mode.\nPatience is the play.",
        ],
        "supporting": [
            "Your body is asking for less intensity. Honor that.",
            "Patience isn\u2019t passive \u2014 it\u2019s strategic. Easy does it today.",
            "Avoid big decisions when you\u2019re not fully sharp.",
            "Rest now, execute later. Timing is everything.",
        ],
    },
    "Guard Mode": {
        "headlines": [
            "Not your day to push.\nProtect your energy.",
            "Guard your reserves.\nToday is for recovery.",
            "Low energy day.\nThe best move might be no move.",
            "Your body needs rest.\nRespect it.",
        ],
        "supporting": [
            "The best decision today might be no decision at all.",
            "Protect your energy \u2014 mind, body, and wallet.",
            "Recovery is an investment, not a loss.",
            "Even the best need rest days. This is yours.",
        ],
    },
}

# Tier-specific color accents (for frontend — tuned for dark backgrounds)
EDGE_COLORS = {
    "Peak Execution": "#4ADE80",   # supportive green
    "Steady State": "#66BB6A",     # lighter green
    "Controlled Mode": "#F7A53F",  # brand amber
    "Guard Mode": "#FB7185",       # softened red
}

# Edge context — the body & mind block below the top bar.
# nav_headline: short headline shown in the nav bar.
# body_mind / body_mind_stress: summary line with score placeholders.
# tagline: the memorable "edge tagline" (line 2 below nav).
# bridge: micro-label that ties state → market card below.
EDGE_CONTEXT = {
    "Peak Execution": {
        "context": "High clarity. <strong>Size your best ideas.</strong> High energy.",
        "tagline": "Press your advantage",
        "bridge": "For a peak day",
        "nav_headline": "You're sharp today",
        "body_mind": "Your body & mind are fully aligned.",
        "body_mind_stress": "Your body & mind are fully aligned, but stress is elevated.",
    },
    "Steady State": {
        "context": "Not a peak day. <strong>Trade clean.</strong> Stay controlled.",
        "tagline": "Discipline > Aggression",
        "bridge": "For a steady day",
        "nav_headline": "You're in rhythm today",
        "body_mind": "Your body & mind are in rhythm.",
        "body_mind_stress": "Your body & mind are in rhythm, but stress is elevated.",
    },
    "Controlled Mode": {
        "context": "Not fully sharp. <strong>Reduce exposure.</strong> Tighten up.",
        "tagline": "Precision > Volume",
        "bridge": "For a recovery day",
        "nav_headline": "Stay controlled today",
        "body_mind": "Your body & mind are slightly off.",
        "body_mind_stress": "Your body & mind are slightly off, and stress is elevated.",
    },
    "Guard Mode": {
        "context": "This is where mistakes happen. <strong>Step back.</strong>",
        "tagline": "Preservation > Participation",
        "bridge": "For a rest day",
        "nav_headline": "Protect your energy today",
        "body_mind": "Your body & mind need recovery.",
        "body_mind_stress": "Your body & mind need recovery, and stress is elevated.",
    },
}


def get_edge_declaration(edge_state: str) -> dict:
    """Get a rotating declaration for the given edge state.

    Returns: {state, headline, supporting_line, color, context, tagline,
              nav_headline, body_mind, body_mind_stress}
    """
    bank = DECLARATIONS.get(edge_state, DECLARATIONS["Steady State"])
    ctx = EDGE_CONTEXT.get(edge_state, EDGE_CONTEXT["Steady State"])

    # Use day-of-year as seed for daily rotation (same declaration all day)
    today_seed = date.today().timetuple().tm_yday
    headline_idx = today_seed % len(bank["headlines"])
    support_idx = today_seed % len(bank["supporting"])

    return {
        "state": edge_state,
        "headline": bank["headlines"][headline_idx],
        "supporting_line": bank["supporting"][support_idx],
        "color": EDGE_COLORS.get(edge_state, "#1565C0"),
        "context": ctx["context"],
        "tagline": ctx["tagline"],
        "bridge": ctx["bridge"],
        "nav_headline": ctx["nav_headline"],
        "body_mind": ctx["body_mind"],
        "body_mind_stress": ctx["body_mind_stress"],
    }


# ── Lazy Sync & Retrieval ────────────────────────────────────────────────

def get_today_edge(user, bypass_cache: bool = False) -> dict | None:
    """Get today's Your Edge state for a user. Returns None if no wearable connected.

    Uses a two-layer cache to minimise DB queries:
      1. Flask ``g`` — eliminates duplicate calls within the same request
         (e.g. context processor + Pal Chat on one page load).
      2. Flask ``session`` — persists the result for the whole day so
         subsequent requests (chat messages, page navigations) skip the DB.

    Pass ``bypass_cache=True`` to force a fresh DB/API lookup (e.g. after
    a manual sync or new wearable connection).

    Returns: {state, headline, supporting_line, color, vitality_score, tier} or None
    """
    from flask import g, session

    today_str = date.today().isoformat()

    # ── Layer 1: request-level cache (Flask g) ──
    if not bypass_cache:
        cached = getattr(g, "_edge_cache", None)
        if cached is not None:
            # cached can be False (meaning "looked up, nothing there")
            return cached if cached else None

    # ── Layer 2: session-level cache (survives across requests) ──
    # Required keys guard: if a deploy adds new fields (e.g. context,
    # tagline), stale session data missing those keys is discarded
    # automatically so the template never renders blank values.
    _REQUIRED_EDGE_KEYS = {"state", "color", "context", "tagline", "bridge", "nav_headline"}

    if not bypass_cache:
        sess_edge = session.get("_edge_cached")
        if (
            sess_edge
            and sess_edge.get("_date") == today_str
            and _REQUIRED_EDGE_KEYS.issubset(sess_edge)
        ):
            g._edge_cache = sess_edge
            return sess_edge

    # ── Miss on both layers — query DB / trigger lazy sync ──
    signal = get_or_sync_vitality(user)
    if signal is None:
        g._edge_cache = False          # remember the miss for this request
        session.pop("_edge_cached", None)
        return None

    decl = get_edge_declaration(signal.edge_state)
    decl["vitality_score"] = signal.vitality_score
    decl["tier"] = signal.vitality_tier
    decl["sleep_score"] = signal.sleep_score
    decl["activity_score"] = signal.activity_score
    decl["readiness_score"] = signal.readiness_score
    decl["stress_pct"] = signal.stress_pct

    # Store in both caches
    g._edge_cache = decl
    session["_edge_cached"] = {**decl, "_date": today_str}
    return decl


def get_or_sync_vitality(user):
    """Get the current VitalitySignal for a user — **never blocks on Oura API**.

    Strategy (stale-while-revalidate):
      1. If a fresh signal exists in DB → return it immediately.
      2. If a stale signal exists → return it immediately AND kick off a
         background thread to refresh from Oura for the *next* request.
      3. If no signal exists at all (e.g. freshly connected, Oura hasn't
         synced yet) → return None immediately AND kick off a background
         refresh so data is ready on a subsequent page load.

    This ensures page rendering is never held hostage by Oura API latency.

    Returns: VitalitySignal instance or None.
    """
    from app.models import WearableConnection, VitalitySignal
    import os

    # Find active wearable connection
    conn = WearableConnection.query.filter_by(
        user_id=user.id, is_active=True
    ).first()

    if conn is None:
        return None

    today = date.today()

    # Check for cached signal for today
    signal = VitalitySignal.query.filter_by(
        user_id=user.id, date=today
    ).first()

    if signal is not None:
        stale_hours = int(os.getenv("WEARABLE_SYNC_STALE_HOURS", "4"))
        # Fast-lane: aggressively refresh during the first 24 hours after
        # a new Oura connection so the user sees data on their next visit.
        if conn.connected_at and (
            datetime.utcnow() - conn.connected_at
        ).total_seconds() < 86400:
            stale_hours = 0.5  # 30 minutes
        is_fresh = (
            signal.created_at
            and (datetime.utcnow() - signal.created_at).total_seconds()
            < stale_hours * 3600
        )
        if is_fresh:
            return signal
        # Stale — return it now, refresh in background
        _schedule_background_sync(user.id, conn.id, today)
        return signal

    # No signal for today — try yesterday as fallback (Oura's daily scores
    # are often not available until mid-morning; yesterday's data from the
    # previous night's sleep is still highly relevant).
    from datetime import timedelta
    yesterday = today - timedelta(days=1)
    fallback = VitalitySignal.query.filter_by(
        user_id=user.id, date=yesterday
    ).first()

    # Kick off background sync for today regardless
    _schedule_background_sync(user.id, conn.id, today)

    if fallback is not None:
        logger.info(
            "No Oura signal for today (%s), using yesterday's (%s) for user %s",
            today, yesterday, user.id,
        )
        return fallback

    return None


def _schedule_background_sync(user_id: int, connection_id: int, target_date: date):
    """Fire-and-forget background Oura sync. Safe to call multiple times;
    a per-user lock prevents duplicate concurrent syncs within the same
    gunicorn worker."""

    # Get or create a per-user lock
    with _sync_locks_guard:
        if user_id not in _sync_locks:
            _sync_locks[user_id] = threading.Lock()
        lock = _sync_locks[user_id]

    # If another thread is already syncing for this user, skip
    if not lock.acquire(blocking=False):
        logger.debug("Background sync already running for user %s, skipping", user_id)
        return

    # Capture the app reference while we still have a request context.
    # current_app is a thread-local proxy that won't be available inside
    # the background thread.
    from flask import current_app
    app = current_app._get_current_object()

    def _do_sync():
        try:
            from app import db
            from app.models import WearableConnection

            with app.app_context():
                conn = db.session.get(WearableConnection, connection_id)
                if conn is None or not conn.is_active:
                    logger.warning(
                        "Background sync: connection %s not found/inactive",
                        connection_id,
                    )
                    return

                # Re-fetch user to bind to this session
                from app.models import User
                user = db.session.get(User, user_id)
                if user is None:
                    return

                _sync_from_oura(user, conn, target_date)
        except Exception as exc:
            logger.error(
                "Background Oura sync failed for user %s: %s", user_id, exc
            )
        finally:
            lock.release()

    thread = threading.Thread(target=_do_sync, daemon=True, name=f"oura-sync-{user_id}")
    thread.start()
    logger.info("Kicked off background Oura sync for user %s", user_id)


def _sync_from_oura(user, connection, target_date: date):
    """Sync today's data from Oura and store as VitalitySignal."""
    from app import db
    from app.models import VitalitySignal
    from app.wearables.oura import fetch_daily_data
    from datetime import timedelta

    # Fetch a 2-day window: Oura may not have today's scores ready yet
    # (daily readiness/sleep are calculated after the night ends and
    # sometimes appear under yesterday's date).
    start = (target_date - timedelta(days=1)).isoformat()
    end = target_date.isoformat()

    daily_data = fetch_daily_data(connection, start, end)
    if not daily_data:
        logger.info("No Oura data returned for user %s on %s", user.id, target_date)
        return None

    # Prefer today's data, fall back to yesterday's
    day = None
    for d in reversed(daily_data):  # newest first
        if d.get("date") == target_date.isoformat():
            day = d
            break
    if day is None:
        day = daily_data[-1]  # most recent available

    score, tier, edge_state = compute_vitality_signal(
        readiness=day.get("readiness_score") or 0,
        sleep=day.get("sleep_score") or 0,
        hrv_balance=day.get("hrv_balance") or 0,
        stress_high_pct=day.get("stress_pct") or 0,
    )

    # Upsert — update if exists, create if not
    signal = VitalitySignal.query.filter_by(
        user_id=user.id, date=target_date
    ).first()

    if signal is None:
        signal = VitalitySignal(user_id=user.id, date=target_date)

    signal.readiness_score = day.get("readiness_score")
    signal.sleep_score = day.get("sleep_score")
    signal.activity_score = day.get("activity_score")
    signal.hrv_balance = day.get("hrv_balance")
    signal.resting_hr = day.get("resting_hr")
    signal.stress_pct = day.get("stress_pct")
    signal.vitality_score = score
    signal.vitality_tier = tier
    signal.edge_state = edge_state
    signal.source_provider = "oura"
    signal.created_at = datetime.utcnow()

    db.session.add(signal)

    # Update last sync timestamp on connection
    connection.last_sync_at = datetime.utcnow()

    db.session.commit()
    logger.info(
        "Synced Vitality Signal for user %s: score=%s tier=%s edge=%s",
        user.id, score, tier, edge_state,
    )
    return signal
