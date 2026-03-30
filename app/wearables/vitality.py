"""Vitality Signal engine — computation, lazy sync, and declaration copy bank."""

from __future__ import annotations

import logging
import random
from datetime import date, datetime, timedelta

logger = logging.getLogger("upliftpal.wearables")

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
            "Peak day.\nEverything you\u2019ve prepared for — today.",
            "Your body says go.\nTrust it.",
        ],
        "supporting": [
            "Your body is primed. Make the moves you\u2019ve been planning.",
            "High readiness, sharp mind. Lean into it.",
            "This is when the best decisions get made.",
            "The edge is yours today. Use it.",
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
            "Stay the course. Trust your process.",
            "Not peak, not low — the sweet spot for steady progress.",
            "Consistency wins. Today is a consistency day.",
            "Your foundation is solid. Build on it.",
        ],
    },
    "Controlled Mode": {
        "headlines": [
            "Today\u2019s edge is patience.",
            "Your body is recovering.\nSmart play: observe, don\u2019t act.",
            "Controlled day.\nLet the opportunities come to you.",
            "Recovery mode.\nPatience is the play.",
        ],
        "supporting": [
            "Your body is recovering. Smart play: observe, don\u2019t act.",
            "The best traders know when to sit on their hands.",
            "Patience isn\u2019t passive — it\u2019s strategic.",
            "Rest now, execute later. Timing is everything.",
        ],
    },
    "Guard Mode": {
        "headlines": [
            "You\u2019re not in a trading state today.\nProtect your energy.",
            "Guard your reserves.\nToday is for recovery.",
            "Low energy day.\nThe best decision might be no decision.",
            "Your body needs rest.\nRespect it.",
        ],
        "supporting": [
            "The best decision today might be no decision at all.",
            "Protect your capital — financial and physical.",
            "Recovery is an investment, not a loss.",
            "Even the best need rest days. This is yours.",
        ],
    },
}

# Tier-specific color accents (for frontend)
EDGE_COLORS = {
    "Peak Execution": "#2E7D32",   # green
    "Steady State": "#1565C0",     # blue
    "Controlled Mode": "#F57F17",  # amber
    "Guard Mode": "#C62828",       # red
}


def get_edge_declaration(edge_state: str) -> dict:
    """Get a rotating declaration for the given edge state.

    Returns: {state, headline, supporting_line, color}
    """
    bank = DECLARATIONS.get(edge_state, DECLARATIONS["Steady State"])

    # Use day-of-year as seed for daily rotation (same declaration all day)
    today_seed = date.today().timetuple().tm_yday
    headline_idx = today_seed % len(bank["headlines"])
    support_idx = today_seed % len(bank["supporting"])

    return {
        "state": edge_state,
        "headline": bank["headlines"][headline_idx],
        "supporting_line": bank["supporting"][support_idx],
        "color": EDGE_COLORS.get(edge_state, "#1565C0"),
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
    if not bypass_cache:
        sess_edge = session.get("_edge_cached")
        if sess_edge and sess_edge.get("_date") == today_str:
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

    # Store in both caches
    g._edge_cache = decl
    session["_edge_cached"] = {**decl, "_date": today_str}
    return decl


def get_or_sync_vitality(user):
    """Get the current VitalitySignal for a user, syncing if stale.

    Returns: VitalitySignal instance or None.
    """
    from app import db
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
        # Check if it's fresh enough (within stale threshold)
        stale_hours = int(os.getenv("WEARABLE_SYNC_STALE_HOURS", "4"))
        if signal.created_at and (
            datetime.utcnow() - signal.created_at
        ).total_seconds() < stale_hours * 3600:
            return signal

    # Sync from provider
    try:
        signal = _sync_from_oura(user, conn, today)
    except Exception as exc:
        logger.error("Vitality sync failed for user %s: %s", user.id, exc)
        # Return stale signal if available
        if signal is not None:
            return signal
        # Try to return most recent signal as fallback
        return VitalitySignal.query.filter_by(
            user_id=user.id
        ).order_by(VitalitySignal.date.desc()).first()

    return signal


def _sync_from_oura(user, connection, target_date: date):
    """Sync today's data from Oura and store as VitalitySignal."""
    from app import db
    from app.models import VitalitySignal
    from app.wearables.oura import fetch_daily_data

    start = target_date.isoformat()
    end = target_date.isoformat()

    daily_data = fetch_daily_data(connection, start, end)
    if not daily_data:
        logger.info("No Oura data returned for user %s on %s", user.id, target_date)
        return None

    day = daily_data[0]  # Most recent day's data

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
