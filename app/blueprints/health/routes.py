"""Health blueprint routes leveraging Agentic AI for coaching and visualization."""

import logging
from typing import Optional
from flask import render_template, request, jsonify
from flask_login import login_required, current_user
from . import health_bp
from .services import macro_targets, hydration_tip, physique_insight
from app.ai import (
    generate_mind_reset,
    generate_workout,
    analyze_meal,
    analyze_macro_photo,
    transformation_preview,
    generate_body_render,
)
from app import db
from app.models import Preference

logger = logging.getLogger("upliftpal.health")

GOAL_LABELS = {
    "cut": "6-Pack & Lean",
    "bulk": "6-Pack & Bulk",
    "recomp": "Mind & Body Harmony",
}

VISION_CUES = {
    "cut": "tighter waistline, sharper midsection, and increased vascularity",
    "bulk": "fuller shoulders, thicker legs, and more visible muscle density",
    "recomp": "balanced tone, confident posture, and steady energy",
}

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
    goal = (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = _normalize_fitness_level(prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    default_weight = (prefs.target_weight if prefs and prefs.target_weight else 180)
    if prefs and (prefs.projection_weeks is None or prefs.projection_weeks != 12):
        prefs.projection_weeks = 12
        db.session.add(prefs)
        db.session.commit()
    default_weeks = (prefs.projection_weeks if prefs and prefs.projection_weeks else 12)
    default_gender = (prefs.gender if prefs and prefs.gender else "")
    macro_defaults = macro_targets(default_weight, goal)
    hydration = hydration_tip(goal)
    insight = physique_insight(goal, False)
    goal_label = GOAL_LABELS.get(goal, goal.title())
    return render_template(
        "health/overview.html",
        prefs=prefs,
        macro_defaults=macro_defaults,
        hydration=hydration,
        default_weight=default_weight,
        default_goal=goal,
        default_weeks=default_weeks,
        default_gender=default_gender,
        default_insight=insight,
        goal_value=goal,
        level_value=level,
        goal_label=goal_label,
    )

@health_bp.route("/macros", methods=["POST"])
@login_required
def macros():
    try:
        weight = float(request.form.get("weight", "180"))
    except ValueError:
        weight = 180.0
    prefs = current_user.preferences
    goal = request.form.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    weeks = request.form.get("weeks") or (str(prefs.projection_weeks) if prefs and prefs.projection_weeks else "12")
    try:
        weeks_value = int(weeks)
    except ValueError:
        weeks_value = 12
    gender = (request.form.get("gender") or "").strip()
    photo = request.files.get("physique_photo")
    photo_bytes = None
    photo_mime = None
    if photo and photo.filename:
        photo_bytes = photo.read()
        photo_mime = photo.mimetype
    macros = macro_targets(weight, goal)
    ai_insight = analyze_macro_photo(goal, weight, photo_bytes, photo_mime) if photo_bytes else None
    insight = ai_insight or physique_insight(goal, bool(photo_bytes))
    if not prefs:
        prefs = Preference(user=current_user)
        db.session.add(prefs)
    changed = False
    if prefs.health_goal != goal:
        prefs.health_goal = goal
        changed = True
    if prefs.target_weight != weight:
        prefs.target_weight = weight
        changed = True
    if prefs.projection_weeks != weeks_value:
        prefs.projection_weeks = weeks_value
        changed = True
    if (prefs.gender or "") != gender:
        prefs.gender = gender
        changed = True
    if changed:
        db.session.commit()
    return {"macros": macros, "insight": insight}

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
    elif field == "target_weight":
        try:
            weight_val = float(value)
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
    result = analyze_meal(description, photo_bytes, photo_mime)
    note = ""
    if photo_bytes and not description.strip():
        note = "Pal analyzed your meal photo."
    elif photo_bytes and description.strip():
        note = "Pal blended your meal photo with your notes."
    elif not photo_bytes:
        note = "Manual entry analyzed."
    return {"analysis": result, "note": note, "image": None}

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
    try:
        weight_value = float(weight_raw) if weight_raw is not None else None
    except (TypeError, ValueError):
        weight_value = None
    gender = request.args.get("gender") or (prefs.gender if prefs and prefs.gender else "")
    return goal, level, weeks_value, weight_value, gender

def _vision_summary(goal: str, level: str, weeks: int) -> str:
    label = GOAL_LABELS.get(goal, goal.title())
    cues = VISION_CUES.get(goal, "better muscle tone and recovery")
    return (
        f"{weeks}-week {label} projection: Expect {cues}. "
        "Stay consistent with macros, training, and recovery to match the render."
    )

def _safe_ai(callable_obj, *args):
    logger.info("AI call start func=%s args=%s", callable_obj.__name__, args)
    try:
        result = callable_obj(*args)
        logger.info("AI call success func=%s", callable_obj.__name__)
        return result
    except Exception as exc:
        logger.exception("AI call failed func=%s", callable_obj.__name__)
        return f"[AI error: {exc}]"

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
    target_weight = request.form.get("weight")
    if not target_weight and prefs and prefs.target_weight:
        target_weight = prefs.target_weight
    try:
        target_weight_value = float(target_weight)
    except (TypeError, ValueError):
        target_weight_value = None
    gender = request.form.get("gender")
    if not gender and prefs:
        gender = prefs.gender
    preview = _vision_summary(goal, level, weeks_value)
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
        }
    render, render_error = generate_body_render(
        goal,
        level,
        weeks_value,
        reference_photo=photo_bytes,
        reference_mime=photo_mime,
        target_weight=target_weight_value,
        gender=gender,
    )
    notice = None
    if render and render_error:
        notice = render_error
        render_error = None
    response = {"preview": preview, "image": render, "error": render_error}
    if notice:
        response["notice"] = notice
    return response

@health_bp.route("/ai/mind_reset")
@login_required
def mind_reset():
    """Generate personalized Mind Reset exercises."""
    focus = request.args.get("focus", "energy")  # stress/energy/clarity/calm
    duration = request.args.get("duration", "5")  # 2/5/10 minutes
    try:
        duration_int = int(duration)
    except (TypeError, ValueError):
        duration_int = 5
    from app.ai import generate_mind_reset
    return {"exercise": _safe_ai(generate_mind_reset, focus, duration_int)}
