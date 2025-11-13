"""Health blueprint routes leveraging Agentic AI for coaching and visualization."""

from concurrent.futures import ThreadPoolExecutor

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

@health_bp.route("/ai/coach")
@login_required
def coach():
    prefs = current_user.preferences
    goal = request.args.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = request.args.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")

    def _safe(callable_obj, *args):
        try:
            return callable_obj(*args)
        except Exception as exc:
            return f"[AI error: {exc}]"

    with ThreadPoolExecutor(max_workers=2) as executor:
        workout_future = executor.submit(_safe, generate_workout, goal, level)
        preview_future = executor.submit(_safe, transformation_preview, goal, level)
        workout = workout_future.result()
        preview = preview_future.result()

    return {"workout": workout, "preview": preview}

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
    preview = transformation_preview(goal, level, weeks=weeks_value)
    photo = request.files.get("reference_photo")
    render = None
    if photo and photo.filename:
        render = generate_body_render(goal, level, weeks_value)
    else:
        render = generate_body_render(goal, level, weeks_value)
    return {"preview": preview, "image": render}
