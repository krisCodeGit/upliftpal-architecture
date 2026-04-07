"""Health blueprint routes leveraging Agentic AI for coaching and visualization."""

import logging
import os
import time
import uuid
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from flask import render_template, request, redirect, url_for, flash, current_app
from flask_login import login_required, current_user
from . import health_bp
from .services import (
    macro_targets,
    nutrition_goal_guidance,
    nutrition_estimate_note,
    physique_insight,
    convert_weight_to_lbs,
    format_weight_value,
    normalize_weight_unit,
    resolve_macro_weight_lbs,
    weight_unit_label,
)
from app.ai import (
    generate_mind_reset,
    generate_workout,
    analyze_meal,
    analyze_macro_photo,
    transformation_preview,
    render_body_safe,
    mask_provider_names_for_ui,
)
from app import db
from app.models import Preference, Event, EventRSVP, EventReport, User
from app.audit import log_audit_event

logger = logging.getLogger("upliftpal.health")

GOAL_LABELS = {
    "cut": "Lose Fat",
    "bulk": "Build Muscle",
    "recomp": "Lean & Strong",
}

MEAL_GOAL_LABELS = {
    "cut": "Lose Fat",
    "bulk": "Build Muscle",
    "recomp": "Lean & Strong",
}

VISION_CUES = {
    "cut": "tighter waistline, sharper midsection, and increased vascularity",
    "bulk": "fuller shoulders, thicker legs, and more visible muscle density",
    "recomp": "balanced tone, confident posture, and steady energy",
}

SOCIAL_CATEGORIES = ["hiit", "mind_body", "run", "walk", "yoga", "lift", "other"]
SOCIAL_CATEGORY_LABELS = {
    "hiit": "HIIT",
    "mind_body": "Mind & Body",
    "run": "Run",
    "walk": "Walk",
    "yoga": "Yoga",
    "lift": "Lift",
    "other": "Other",
}


def _member_first_name() -> str:
    return (current_user.first_name or current_user.username or "friend").strip() or "friend"


def _health_goal_label(goal: Optional[str]) -> str:
    goal_value = (goal or "recomp").strip().lower()
    return GOAL_LABELS.get(goal_value, "Lean & Strong")


def _vision_hook(name: str, goal: str, weeks: int) -> Dict[str, str]:
    goal_label = _health_goal_label(goal)
    return {
        "headline": f"Closer than you think, {name}.",
        "support": f"A conservative {weeks}-week look at your {goal_label.lower()} path.",
        "bridge": "Consistency changes the mirror.",
    }


def _edge_mind_reset_default() -> str:
    """Return the suggested Mind Reset type based on Your Edge state, or empty string."""
    try:
        from app.wearables.vitality import get_today_edge
        _edge = get_today_edge(current_user)
        if _edge:
            _tier = _edge.get("tier", "")
            if _tier == "peak":
                return "ENERGIZED"
            elif _tier in ("recovery", "conserve"):
                return "CALM"
            elif _tier == "steady":
                return "FOCUSED"
    except Exception:
        pass
    return ""


def _mind_reset_hook(name: str, desired_effect: str, total_time: str) -> Dict[str, str]:
    import random
    effect = (desired_effect or "CALM").strip().upper()
    time_num = "5" if str(total_time).strip().startswith("5") else "2"

    # Rotating hook patterns: situational, identity, curiosity, direct
    calm_hooks = [
        f"{name}, {time_num} minutes of calm now can sharpen your next decision.",
        f"{name}, pause here — this is where most people push through and lose clarity.",
        f"{name}, this is what sharp people do before their next move.",
        f"{name}, quick reset — your brain needs this more than you think.",
    ]
    focused_hooks = [
        f"{name}, {time_num} minutes of focus now means sharper decisions all day.",
        f"{name}, your attention has been split — take {time_num} minutes to get it back.",
        f"{name}, this is how consistent performers prepare for deep work.",
        f"{name}, {time_num} minutes to cut the noise before your next move.",
    ]
    energized_hooks = [
        f"{name}, {time_num} minutes to reset your energy before your next move.",
        f"{name}, your energy dipped — this gets it back faster than coffee.",
        f"{name}, this is what high performers do when they feel the drag.",
        f"{name}, quick energy reset — {time_num} minutes changes your next hour.",
    ]

    hooks = calm_hooks
    if effect == "FOCUSED":
        hooks = focused_hooks
    elif effect == "ENERGIZED":
        hooks = energized_hooks

    bridges = [
        "Do this before your next move.",
        "Not later. Now.",
        "This is the right moment.",
        "Start before you think about it.",
    ]

    return {"hook": random.choice(hooks), "bridge": random.choice(bridges)}


def _filters_active() -> bool:
    return any(
        [
            (request.args.get("city") or "").strip(),
            (request.args.get("category") or "").strip(),
            (request.args.get("level") or "").strip(),
            (request.args.get("beginner") or "").strip(),
            (request.args.get("range") or "").strip(),
        ]
    )
SOCIAL_LEVELS = ["any", "beginner", "intermediate", "advanced"]
SOCIAL_TYPES = ["in_person", "virtual"]

def _is_admin() -> bool:
    allowed = current_app.config.get("ADMIN_EMAILS", []) or []
    email = (current_user.email or "").strip().lower()
    return bool(email and email in allowed)

def _socials_create_access() -> tuple[bool, str]:
    if _is_admin():
        return True, "admin"
    subscription = current_user.subscription
    if subscription and subscription.is_active():
        return True, "premium"
    return False, "premium_required"

def _event_status_allowed(event: Event) -> bool:
    if event.status == "published":
        return True
    return _is_admin() or event.creator_user_id == current_user.id

def _event_counts(event_ids: List[int]) -> Dict[int, Dict[str, int]]:
    if not event_ids:
        return {}
    rows = (
        db.session.query(EventRSVP.event_id, EventRSVP.status, db.func.count(EventRSVP.id))
        .filter(EventRSVP.event_id.in_(event_ids), EventRSVP.status != "cancelled")
        .group_by(EventRSVP.event_id, EventRSVP.status)
        .all()
    )
    counts: Dict[int, Dict[str, int]] = {event_id: {"going": 0, "interested": 0} for event_id in event_ids}
    for event_id, status, count in rows:
        bucket = counts.setdefault(event_id, {"going": 0, "interested": 0})
        if status == "going":
            bucket["going"] = int(count)
        elif status == "interested":
            bucket["interested"] = int(count)
    return counts

def _event_query_base():
    return Event.query.filter(Event.status == "published")

def _parse_event_filters():
    city = (request.args.get("city") or "").strip()
    category = (request.args.get("category") or "").strip().lower()
    level = (request.args.get("level") or "").strip().lower()
    beginner_only = (request.args.get("beginner") or "").strip().lower() in {"1", "true", "yes", "on"}
    return city, category, level, beginner_only

def _apply_event_filters(query):
    city, category, level, beginner_only = _parse_event_filters()
    if city:
        query = query.filter(Event.city.ilike(f"%{city}%"))
    if category in SOCIAL_CATEGORIES:
        query = query.filter(Event.category == category)
    if level in SOCIAL_LEVELS:
        query = query.filter(Event.level == level)
    if beginner_only:
        query = query.filter(Event.level.in_(["any", "beginner"]))
    return query

def _upcoming_week_query():
    now = datetime.utcnow()
    week_end = now + timedelta(days=7)
    query = _event_query_base().filter(Event.starts_at >= now, Event.starts_at <= week_end)
    return _apply_event_filters(query)

def _rsvp_for_user(event_id: int) -> Optional[EventRSVP]:
    return EventRSVP.query.filter_by(event_id=event_id, user_id=current_user.id).first()

def _format_event_dt(value: datetime) -> str:
    return value.strftime("%a %b %d, %I:%M%p").replace(" 0", " ").replace("AM", "am").replace("PM", "pm")

def _normalize_fitness_level(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"low", "beginner", "novice"}:
        return "beginner"
    if normalized in {"mid", "medium", "intermediate"}:
        return "intermediate"
    if normalized in {"high", "advanced", "athlete"}:
        return "advanced"
    return "intermediate"

def _workout_minutes(value: Optional[str]) -> int:
    raw = (value or "").strip().lower()
    if raw in {"5", "05", "5m", "5min"}:
        return 5
    if raw in {"15", "15m", "15min"}:
        return 15
    if raw in {"30", "30+", "30plus", "30min", "30m"}:
        return 30
    try:
        minutes = int(raw)
        return minutes if minutes > 0 else 30
    except ValueError:
        return 30

@health_bp.route("/")
@login_required
def overview():
    prefs = current_user.preferences
    now = datetime.utcnow()
    first_visit_health = current_user.visited_health_at is None
    if first_visit_health:
        current_user.visited_health_at = now
        db.session.commit()
    goal = (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = _normalize_fitness_level(prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    display_weight_unit = normalize_weight_unit(prefs.weight_unit if prefs else "lb")
    target_weight_lbs = (prefs.target_weight if prefs and prefs.target_weight else None)
    current_weight_lbs = (prefs.current_weight if prefs and prefs.current_weight else None)
    macro_weight_lbs = resolve_macro_weight_lbs(current_weight_lbs, target_weight_lbs, goal)
    if prefs and (prefs.projection_weeks is None or prefs.projection_weeks != 12):
        prefs.projection_weeks = 12
        db.session.add(prefs)
        db.session.commit()
    default_weeks = (prefs.projection_weeks if prefs and prefs.projection_weeks else 12)
    default_gender = (prefs.gender if prefs and prefs.gender else "")
    macro_defaults = macro_targets(macro_weight_lbs, goal, level)
    goal_guidance = nutrition_goal_guidance(goal)
    insight = physique_insight(goal, False)
    goal_label = GOAL_LABELS.get(goal, goal.title())
    filter_active = _filters_active()
    events_query = _upcoming_week_query().order_by(Event.starts_at.asc())
    if filter_active:
        events_query = _apply_event_filters(events_query)
    events_total = events_query.count()
    events = events_query.limit(12 if filter_active else 5).all()
    event_ids = [event.id for event in events]
    counts = _event_counts(event_ids)
    rsvps = (
        EventRSVP.query.filter(EventRSVP.event_id.in_(event_ids), EventRSVP.user_id == current_user.id).all()
        if event_ids
        else []
    )
    rsvp_map = {rsvp.event_id: rsvp.status for rsvp in rsvps}
    cache_seconds = int(os.getenv("HEALTH_PAGE_CARDS_CACHE") or os.getenv("DASHBOARD_HEALTH_CARD_CACHE", "3600"))
    return render_template(
        "health/overview.html",
        prefs=prefs,
        macro_defaults=macro_defaults,
        goal_guidance=goal_guidance,
        macro_weight=macro_weight_lbs,
        macro_weight_display=format_weight_value(target_weight_lbs, display_weight_unit),
        target_weight_display=format_weight_value(target_weight_lbs, display_weight_unit),
        macro_estimate_note=nutrition_estimate_note(macro_weight_lbs),
        display_weight_unit=display_weight_unit,
        display_weight_unit_label=weight_unit_label(display_weight_unit),
        default_goal=goal,
        default_weeks=default_weeks,
        default_gender=default_gender,
        default_insight=insight,
        member_name=_member_first_name(),
        goal_value=goal,
        level_value=level,
        goal_label=goal_label,
        socials_events=events,
        socials_counts=counts,
        socials_rsvp_map=rsvp_map,
        socials_filters=_parse_event_filters(),
        socials_filter_active=filter_active,
        socials_events_total=events_total,
        socials_categories=SOCIAL_CATEGORIES,
        socials_category_labels=SOCIAL_CATEGORY_LABELS,
        first_visit_health=first_visit_health,
        has_seen_first_look=current_user.has_seen_first_look,
        health_cache_ttl_ms=cache_seconds * 1000,
        edge_mind_reset_default=_edge_mind_reset_default(),
    )

@health_bp.route("/macros", methods=["POST"])
@login_required
def macros():
    prefs = current_user.preferences
    weight_unit = normalize_weight_unit(
        request.form.get("weight_unit") or (prefs.weight_unit if prefs and prefs.weight_unit else "lb")
    )
    weight_raw = (request.form.get("weight") or request.form.get("current_weight") or "").strip()
    explicit_target_weight = False
    try:
        if weight_raw:
            weight_display = float(weight_raw)
            if weight_display <= 0:
                raise ValueError
            target_weight = convert_weight_to_lbs(weight_display, weight_unit)
            explicit_target_weight = True
        else:
            raise ValueError
    except ValueError:
        target_weight = prefs.target_weight if prefs and prefs.target_weight else None
    current_weight = prefs.current_weight if prefs and prefs.current_weight else None
    goal = request.form.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    weight = resolve_macro_weight_lbs(current_weight, target_weight, goal)
    weeks = request.form.get("weeks") or (str(prefs.projection_weeks) if prefs and prefs.projection_weeks else "12")
    try:
        weeks_value = int(weeks)
    except ValueError:
        weeks_value = 12
    activity = request.form.get("activity") or request.form.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    activity = _normalize_fitness_level(activity)
    photo = request.files.get("physique_photo")
    photo_bytes = None
    photo_mime = None
    if photo and photo.filename:
        photo_bytes = photo.read()
        photo_mime = photo.mimetype
    macros = macro_targets(weight, goal, activity)
    ai_insight = analyze_macro_photo(goal, weight, photo_bytes, photo_mime) if photo_bytes else None
    insight = ai_insight or physique_insight(goal, bool(photo_bytes))
    if not prefs:
        prefs = Preference(user=current_user)
        db.session.add(prefs)
    changed = False
    if prefs.health_goal != goal:
        prefs.health_goal = goal
        changed = True
    if explicit_target_weight and prefs.target_weight != target_weight:
        prefs.target_weight = target_weight
        changed = True
    if prefs.projection_weeks != weeks_value:
        prefs.projection_weeks = weeks_value
        changed = True
    if prefs.fitness_level != activity:
        prefs.fitness_level = activity
        changed = True
    if prefs.weight_unit != weight_unit:
        prefs.weight_unit = weight_unit
        changed = True
    if changed:
        db.session.commit()
    return {
        "macros": macros,
        "insight": insight,
        "guidance_html": nutrition_goal_guidance(goal),
        "estimate_note": nutrition_estimate_note(weight),
    }

@health_bp.route("/preferences", methods=["POST"])
@login_required
def save_preferences():
    data = request.get_json(silent=True) or {}
    field = data.get("field")
    value = data.get("value")
    prefs = current_user.preferences
    if not prefs:
        prefs = Preference(user=current_user)
        db.session.add(prefs)
    changed = False
    if field == "health_goal":
        normalized = value or "recomp"
        if prefs.health_goal != normalized:
            prefs.health_goal = normalized
            changed = True
    elif field == "current_weight":
        unit = normalize_weight_unit(prefs.weight_unit if prefs and prefs.weight_unit else "lb")
        if value in (None, ""):
            weight_val = None
        else:
            try:
                entered_weight = float(value)
                if entered_weight <= 0:
                    raise ValueError
                weight_val = convert_weight_to_lbs(entered_weight, unit)
            except (TypeError, ValueError):
                return {"status": "error", "message": "Invalid weight"}, 400
        if prefs.current_weight != weight_val:
            prefs.current_weight = weight_val
            changed = True
    elif field == "target_weight":
        unit = normalize_weight_unit(prefs.weight_unit if prefs and prefs.weight_unit else "lb")
        if value in (None, ""):
            weight_val = None
        else:
            try:
                entered_weight = float(value)
                if entered_weight <= 0:
                    raise ValueError
                weight_val = convert_weight_to_lbs(entered_weight, unit)
            except (TypeError, ValueError):
                return {"status": "error", "message": "Invalid weight"}, 400
        if prefs.target_weight != weight_val:
            prefs.target_weight = weight_val
            changed = True
    elif field == "projection_weeks":
        try:
            weeks_val = int(value)
        except (TypeError, ValueError):
            return {"status": "error", "message": "Invalid weeks"}, 400
        if prefs.projection_weeks != weeks_val:
            prefs.projection_weeks = weeks_val
            changed = True
    elif field == "gender":
        normalized = value or ""
        if (prefs.gender or "") != normalized:
            prefs.gender = normalized
            changed = True
    elif field == "fitness_level":
        normalized = _normalize_fitness_level(value)
        if prefs.fitness_level != normalized:
            prefs.fitness_level = normalized
            changed = True
    else:
        return {"status": "ignored"}, 400
    if changed:
        db.session.commit()
    return {"status": "ok", "changed": changed}

@health_bp.route("/meal", methods=["POST"])
@login_required
def meal():
    description = request.form.get("description", "1 bowl chicken burrito with rice and beans")
    meal_image = request.files.get("meal_image")
    photo_bytes = None
    photo_mime = None
    if meal_image and meal_image.filename:
        photo_bytes = meal_image.read()
        photo_mime = meal_image.mimetype
    prefs = current_user.preferences
    member_name = _member_first_name()
    meal_goal = ((prefs.health_goal if prefs and prefs.health_goal else "recomp") or "recomp").strip().lower()
    if meal_goal not in {"cut", "bulk", "recomp"}:
        meal_goal = "recomp"
    result = analyze_meal(
        description,
        photo_bytes,
        photo_mime,
        member_name=member_name,
        goal=meal_goal,
        goal_label=MEAL_GOAL_LABELS.get(meal_goal, "Lean & Strong"),
    )
    if (
        photo_bytes
        and isinstance(result, dict)
        and (result.get("meal_detected") or "").strip().lower() == "no"
        and (description or "").strip()
    ):
        result = analyze_meal(
            description,
            None,
            None,
            member_name=member_name,
            goal=meal_goal,
            goal_label=MEAL_GOAL_LABELS.get(meal_goal, "Lean & Strong"),
        )
    analysis = result.get("analysis") if isinstance(result, dict) else result
    response = {
        "analysis": mask_provider_names_for_ui(analysis or ""),
        "note": mask_provider_names_for_ui((result.get("note") if isinstance(result, dict) else "") or ""),
        "image": None,
    }
    if isinstance(result, dict):
        response.update(
            {
                "meal_detected": result.get("meal_detected"),
                "score": (result.get("score") or ""),
                "score_reason": mask_provider_names_for_ui((result.get("score_reason") or "").strip()),
                "encouragement": mask_provider_names_for_ui((result.get("encouragement") or "").strip()),
                "items": result.get("items") if isinstance(result.get("items"), list) else [],
            }
        )
        # Track first successful meal snap for nudge system
        meal_ok = (result.get("meal_detected") or "").strip().lower() != "no"
        if meal_ok and not current_user.first_meal_snap_at:
            current_user.first_meal_snap_at = datetime.utcnow()
            db.session.commit()
    return response

def _goal_level():
    prefs = current_user.preferences
    goal = request.args.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level_raw = request.args.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    level = _normalize_fitness_level(level_raw)
    return goal, level

def _coach_context():
    prefs = current_user.preferences
    goal = request.args.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level_raw = request.args.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    level = _normalize_fitness_level(level_raw)
    weeks_raw = request.args.get("weeks") or (prefs.projection_weeks if prefs and prefs.projection_weeks else 12)
    try:
        weeks_value = int(weeks_raw)
    except (TypeError, ValueError):
        weeks_value = 12
    weight_raw = request.args.get("weight") or (prefs.target_weight if prefs and prefs.target_weight else None)
    weight_unit = normalize_weight_unit(request.args.get("weight_unit") or (prefs.weight_unit if prefs and prefs.weight_unit else "lb"))
    try:
        weight_value = (
            convert_weight_to_lbs(float(weight_raw), weight_unit)
            if weight_raw is not None
            else None
        )
    except (TypeError, ValueError):
        weight_value = None
    gender = request.args.get("gender") or (prefs.gender if prefs and prefs.gender else "")
    return goal, level, weeks_value, weight_value, gender

def _vision_summary(goal: str, level: str, weeks: int) -> str:
    cues = VISION_CUES.get(goal, "better muscle tone and recovery")
    return (
        f"Expect {cues}. Keep macros, training, and recovery aligned to match the render."
    )

def _safe_ai(callable_obj, *args):
    req_id = f"health_{uuid.uuid4().hex[:8]}"
    started = time.monotonic()
    logger.info("AI call start func=%s args=%s req_id=%s", callable_obj.__name__, args, req_id)
    try:
        result = callable_obj(*args)
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.info("AI call success func=%s duration_ms=%s req_id=%s", callable_obj.__name__, duration_ms, req_id)
        return result
    except Exception as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.exception("AI call failed func=%s duration_ms=%s req_id=%s", callable_obj.__name__, duration_ms, req_id)
        return f"[AI error: {mask_provider_names_for_ui(str(exc))}]"

@health_bp.route("/ai/coach")
@login_required
def coach():
    goal, level, weeks_value, weight_value, gender = _coach_context()
    minutes = _workout_minutes(request.args.get("minutes"))
    return {
        "workout": _safe_ai(generate_workout, goal, level, minutes),
        "preview": _safe_ai(transformation_preview, goal, level, weeks_value, weight_value, gender),
    }

@health_bp.route("/ai/workout")
@login_required
def coach_workout():
    goal, level = _goal_level()
    minutes = _workout_minutes(request.args.get("minutes"))
    return {"workout": _safe_ai(generate_workout, goal, level, minutes)}

@health_bp.route("/ai/preview")
@login_required
def coach_preview():
    goal, level, weeks_value, weight_value, gender = _coach_context()
    return {"preview": _safe_ai(transformation_preview, goal, level, weeks_value, weight_value, gender)}

@health_bp.route("/vision", methods=["POST"])
@login_required
def vision():
    weeks = request.form.get("weeks", "12")
    prefs = current_user.preferences
    goal = request.form.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = request.form.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    try:
        weeks_value = int(weeks)
    except ValueError:
        weeks_value = 12
    gender = request.form.get("gender")
    if not gender and prefs:
        gender = prefs.gender
    preview = _vision_summary(goal, level, weeks_value)
    personalization = _vision_hook(_member_first_name(), goal, weeks_value)
    photo = request.files.get("reference_photo")
    photo_bytes = None
    photo_mime = None
    if photo and photo.filename:
        try:
            photo_bytes = photo.read()
            photo_mime = photo.mimetype
        except Exception:
            logger.exception("failed reading uploaded reference photo")
            photo_bytes = None
            photo_mime = None
    if not photo_bytes:
        return {
            "preview": preview,
            "image": None,
            "notice": "Add a quick, well-lit snapshot if you want Pal to render the future look (optional).",
            **personalization,
        }
    result = render_body_safe(
        goal=goal,
        level=level,
        weeks=weeks_value,
        photo_bytes=photo_bytes,
        photo_mime=photo_mime,
        gender=gender,
    )
    response = {
        "preview": preview,
        "image": result["image"],
        "error": result["error"],
        **personalization,
    }
    if result["notice"]:
        response["notice"] = result["notice"]
    return response

@health_bp.route("/ai/mind_reset")
@login_required
def mind_reset():
    """Generate personalized Mind Reset exercises."""
    desired_effect = (request.args.get("desired_effect") or "").strip().upper()
    if not desired_effect:
        legacy_focus = (request.args.get("focus") or "").strip().lower()
        legacy_map = {
            "stress": "CALM",
            "energy": "ENERGIZED",
            "clarity": "FOCUSED",
            "calm": "CALM",
        }
        desired_effect = legacy_map.get(legacy_focus, "")
    # Default based on Your Edge state if no explicit selection
    if not desired_effect:
        try:
            from app.wearables.vitality import get_today_edge
            _edge = get_today_edge(current_user)
            if _edge:
                _tier = _edge.get("tier", "")
                if _tier == "peak":
                    desired_effect = "ENERGIZED"
                elif _tier in ("recovery", "conserve"):
                    desired_effect = "CALM"
                else:
                    desired_effect = "FOCUSED"
        except Exception:
            pass
    if not desired_effect:
        desired_effect = "CALM"
    total_time = request.args.get("total_time") or ""
    if not total_time:
        legacy_duration = request.args.get("duration") or "2"
        total_time = "5 minutes" if str(legacy_duration).strip().startswith("5") else "2 minutes"
    logger.info("mind reset request desired_effect=%s total_time=%s", desired_effect, total_time)
    from app.ai import generate_mind_reset
    result = _safe_ai(generate_mind_reset, desired_effect, total_time)
    if isinstance(result, dict):
        # Track first mind reset usage for nudge system
        if not current_user.first_mind_reset_at:
            current_user.first_mind_reset_at = datetime.utcnow()
            db.session.commit()
        result.update(_mind_reset_hook(_member_first_name(), desired_effect, total_time))
        return result
    return {"error": mask_provider_names_for_ui(result) or "Pal is unable to reach an external service at this time."}


@health_bp.route("/socials")
@login_required
def socials_list():
    range_label = (request.args.get("range") or "week").strip().lower()
    filter_active = _filters_active()
    now = datetime.utcnow()
    days = 7 if range_label == "week" else 30 if range_label == "month" else 7
    end = now + timedelta(days=days)
    query = _event_query_base().filter(Event.starts_at >= now, Event.starts_at <= end)
    query = _apply_event_filters(query)
    events_total = query.count()
    events_query = query.order_by(Event.starts_at.asc())
    events = events_query.all() if filter_active else events_query.limit(5).all()
    counts = _event_counts([event.id for event in events])
    rsvps = (
        EventRSVP.query.filter(EventRSVP.event_id.in_([event.id for event in events]), EventRSVP.user_id == current_user.id).all()
        if events
        else []
    )
    rsvp_map = {rsvp.event_id: rsvp.status for rsvp in rsvps}
    return render_template(
        "health/socials_list.html",
        events=events,
        socials_counts=counts,
        socials_rsvp_map=rsvp_map,
        range_label=range_label,
        filters=_parse_event_filters(),
        socials_filter_active=filter_active,
        socials_events_total=events_total,
        socials_categories=SOCIAL_CATEGORIES,
        socials_category_labels=SOCIAL_CATEGORY_LABELS,
    )


@health_bp.route("/socials/<int:event_id>")
@login_required
def socials_detail(event_id: int):
    event = Event.query.get_or_404(event_id)
    if not _event_status_allowed(event):
        return ("Not found", 404)
    counts = _event_counts([event.id]).get(event.id, {"going": 0, "interested": 0})
    rsvp = _rsvp_for_user(event.id)
    attendees = (
        db.session.query(EventRSVP, User)
        .join(User, User.id == EventRSVP.user_id)
        .filter(EventRSVP.event_id == event.id, EventRSVP.status == "going")
        .order_by(EventRSVP.created_at.asc())
        .limit(12)
        .all()
    )
    attendee_labels = []
    for rsvp_row, user in attendees:
        name = (user.username or user.email or "").strip()
        if not name:
            continue
        parts = name.split()
        if len(parts) == 1:
            attendee_labels.append(parts[0])
        else:
            attendee_labels.append(f"{parts[0]} {parts[1][0].upper()}.")
    return render_template(
        "health/socials_detail.html",
        event=event,
        counts=counts,
        rsvp_status=rsvp.status if rsvp else "",
        attendee_labels=attendee_labels,
        socials_category_labels=SOCIAL_CATEGORY_LABELS,
    )


@health_bp.route("/socials/<int:event_id>/report", methods=["POST"])
@login_required
def socials_report(event_id: int):
    event = Event.query.get_or_404(event_id)
    if event.status != "published":
        return redirect(url_for("health.socials_list"))
    reason = (request.form.get("reason") or "other").strip()
    notes = (request.form.get("notes") or "").strip()
    report = EventReport(
        event_id=event.id,
        reporter_user_id=current_user.id,
        reason=reason,
        notes=notes,
    )
    db.session.add(report)
    db.session.commit()
    log_audit_event(
        "event.reported",
        user=current_user,
        metadata={"event_id": event.id, "reason": reason},
    )
    flash("Thanks for reporting. We will review this event.", "success")
    return redirect(url_for("health.socials_detail", event_id=event.id))


@health_bp.route("/socials/create", methods=["GET", "POST"])
@login_required
def socials_create():
    can_create, access_reason = _socials_create_access()
    if request.method == "POST":
        if not can_create:
            flash("Socials creation is for premium members right now.", "warning")
            return redirect(url_for("health.socials_create"))
        title = (request.form.get("title") or "").strip()
        start_raw = (request.form.get("starts_at") or "").strip()
        end_raw = (request.form.get("ends_at") or "").strip()
        event_type = (request.form.get("type") or "in_person").strip().lower()
        city = (request.form.get("city") or "").strip()
        venue = (request.form.get("venue") or "").strip()
        category = (request.form.get("category") or "other").strip().lower()
        level = (request.form.get("level") or "any").strip().lower()
        capacity_raw = (request.form.get("capacity") or "").strip()
        description = (request.form.get("description") or "").strip()
        external_url = (request.form.get("external_url") or "").strip()
        cover_image_url = (request.form.get("cover_image_url") or "").strip()

        if not title or not start_raw:
            flash("Title and start time are required.", "warning")
            return redirect(url_for("health.socials_create"))
        try:
            starts_at = datetime.fromisoformat(start_raw)
        except ValueError:
            flash("Invalid start time format.", "warning")
            return redirect(url_for("health.socials_create"))
        ends_at = None
        if end_raw:
            try:
                ends_at = datetime.fromisoformat(end_raw)
            except ValueError:
                flash("Invalid end time format.", "warning")
                return redirect(url_for("health.socials_create"))
        if starts_at <= datetime.utcnow():
            flash("Please choose a future start time.", "warning")
            return redirect(url_for("health.socials_create"))
        if event_type not in SOCIAL_TYPES:
            event_type = "in_person"
        if category not in SOCIAL_CATEGORIES:
            category = "other"
        if level not in SOCIAL_LEVELS:
            level = "any"
        capacity = None
        if capacity_raw:
            try:
                capacity = int(capacity_raw)
            except ValueError:
                flash("Capacity must be a number.", "warning")
                return redirect(url_for("health.socials_create"))

        if _is_admin():
            is_official = True
            status = "published"
        else:
            subscription = current_user.subscription
            if not subscription or not subscription.is_active():
                flash("Socials creation is for premium members right now.", "warning")
                return redirect(url_for("health.socials_list"))
            recent_cutoff = datetime.utcnow() - timedelta(days=7)
            recent_count = (
                Event.query.filter(Event.creator_user_id == current_user.id, Event.created_at >= recent_cutoff)
                .count()
            )
            if recent_count >= 2:
                flash("You have reached the weekly event limit. Try again next week.", "warning")
                return redirect(url_for("health.socials_list"))
            approved_count = Event.query.filter(
                Event.creator_user_id == current_user.id, Event.status == "published"
            ).count()
            is_official = False
            status = "published" if approved_count >= 2 else "pending"

        event = Event(
            creator_user_id=current_user.id,
            is_official=is_official,
            status=status,
            title=title,
            starts_at=starts_at,
            ends_at=ends_at,
            type=event_type,
            city=city,
            venue=venue,
            category=category,
            level=level,
            capacity=capacity,
            description=description,
            external_url=external_url,
            cover_image_url=cover_image_url,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.session.add(event)
        db.session.commit()
        log_audit_event(
            "event.created",
            user=current_user,
            metadata={"event_id": event.id, "status": event.status, "is_official": event.is_official},
        )
        if status == "pending":
            flash("Event submitted for review. We will notify you soon.", "success")
            return redirect(url_for("health.socials_list"))
        flash("Event published.", "success")
        return redirect(url_for("health.socials_detail", event_id=event.id))

    return render_template(
        "health/socials_create.html",
        categories=SOCIAL_CATEGORIES,
        levels=SOCIAL_LEVELS,
        types=SOCIAL_TYPES,
        is_admin=_is_admin(),
        can_create=can_create,
        access_reason=access_reason,
        category_labels=SOCIAL_CATEGORY_LABELS,
    )


@health_bp.route("/socials/admin")
@login_required
def socials_admin():
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("health.socials_list"))
    pending_events = Event.query.filter(Event.status == "pending").order_by(Event.created_at.asc()).all()
    return render_template("health/socials_admin.html", pending_events=pending_events)


@health_bp.route("/socials/admin/<int:event_id>/<action>", methods=["POST"])
@login_required
def socials_admin_action(event_id: int, action: str):
    if not _is_admin():
        flash("Admin access required.", "warning")
        return redirect(url_for("health.socials_list"))
    event = Event.query.get_or_404(event_id)
    action = (action or "").strip().lower()
    if action == "approve":
        event.status = "published"
        db.session.commit()
        log_audit_event("event.approved", user=current_user, metadata={"event_id": event.id})
        flash("Event approved.", "success")
    elif action == "reject":
        event.status = "rejected"
        db.session.commit()
        log_audit_event("event.rejected", user=current_user, metadata={"event_id": event.id})
        flash("Event rejected.", "info")
    elif action == "cancel":
        event.status = "cancelled"
        db.session.commit()
        log_audit_event("event.cancelled", user=current_user, metadata={"event_id": event.id})
        flash("Event cancelled.", "info")
    elif action == "delete":
        EventRSVP.query.filter_by(event_id=event.id).delete(synchronize_session=False)
        EventReport.query.filter_by(event_id=event.id).delete(synchronize_session=False)
        db.session.delete(event)
        db.session.commit()
        log_audit_event("event.deleted", user=current_user, metadata={"event_id": event_id})
        flash("Event deleted.", "warning")
    else:
        flash("Unknown action.", "warning")
    return redirect(url_for("health.socials_admin"))
