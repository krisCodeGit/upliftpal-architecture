"""Health blueprint routes leveraging Agentic AI for coaching and visualization."""

import logging
from flask import render_template, request
from flask_login import login_required, current_user
from . import health_bp
from .services import macro_targets, hydration_tip, physique_insight
from app.ai import (
    generate_workout,
    analyze_meal,
    analyze_macro_photo,
    transformation_preview,
    generate_body_render,
)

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

@health_bp.route("/")
@login_required
def overview():
    prefs = current_user.preferences
    goal = prefs.health_goal or "recomp"
    level = prefs.fitness_level or "intermediate"
    default_weight = 180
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
    goal = request.form.get("goal", "recomp") or "recomp"
    photo = request.files.get("physique_photo")
    photo_bytes = None
    photo_mime = None
    if photo and photo.filename:
        photo_bytes = photo.read()
        photo_mime = photo.mimetype
    macros = macro_targets(weight, goal)
    ai_insight = analyze_macro_photo(goal, weight, photo_bytes, photo_mime) if photo_bytes else None
    insight = ai_insight or physique_insight(goal, bool(photo_bytes))
    return {"macros": macros, "insight": insight}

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
    note = "Meal photo analyzed with vision." if photo_bytes else ""
    return {"analysis": result, "note": note, "image": None}

def _goal_level():
    prefs = current_user.preferences
    goal = request.args.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = request.args.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    return goal, level

def _vision_summary(goal: str, level: str, weeks: int) -> str:
    label = GOAL_LABELS.get(goal, goal.title())
    cues = VISION_CUES.get(goal, "better muscle tone and recovery")
    return (
        f"{weeks}-week {label} projection for an {level} athlete: Expect {cues}. "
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
    goal, level = _goal_level()
    return {
        "workout": _safe_ai(generate_workout, goal, level),
        "preview": _safe_ai(transformation_preview, goal, level),
    }

@health_bp.route("/ai/workout")
@login_required
def coach_workout():
    goal, level = _goal_level()
    return {"workout": _safe_ai(generate_workout, goal, level)}

@health_bp.route("/ai/preview")
@login_required
def coach_preview():
    goal, level = _goal_level()
    return {"preview": _safe_ai(transformation_preview, goal, level)}

@health_bp.route("/vision", methods=["POST"])
@login_required
def vision():
    weeks = request.form.get("weeks", "12")
    goal = request.form.get("goal") or (current_user.preferences.health_goal if current_user.preferences else "recomp")
    level = request.form.get("level") or (current_user.preferences.fitness_level if current_user.preferences else "intermediate")
    try:
        weeks_value = int(weeks)
    except ValueError:
        weeks_value = 12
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
    )
    return {"preview": preview, "image": render, "error": render_error}
