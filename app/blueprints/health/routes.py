"""Health blueprint routes leveraging Agentic AI for coaching and visualization."""

from flask import render_template, request
from flask_login import login_required, current_user
from . import health_bp
from .services import macro_targets, hydration_tip, physique_insight
from app.ai import (
    generate_workout,
    analyze_meal,
    transformation_preview,
    generate_meal_render,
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
    macros = macro_targets(weight, goal)
    insight = physique_insight(goal, bool(photo and photo.filename))
    return {"macros": macros, "insight": insight}

@health_bp.route("/meal", methods=["POST"])
@login_required
def meal():
    description = request.form.get("description", "1 bowl chicken burrito with rice and beans")
    meal_image = request.files.get("meal_image")
    result = analyze_meal(description)
    note = ""
    preview_image = None
    if meal_image and meal_image.filename:
        note = "Meal photo received. Generating vision preview..."
        preview_image = generate_meal_render(description)
        if not preview_image:
            note = "Meal photo received. Vision render unavailable right now."
    return {"analysis": result, "note": note, "image": preview_image}

@health_bp.route("/ai/coach")
@login_required
def coach():
    prefs = current_user.preferences
    goal = request.args.get("goal") or (prefs.health_goal if prefs and prefs.health_goal else "recomp")
    level = request.args.get("level") or (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate")
    workout = generate_workout(goal, level)
    preview = transformation_preview(goal, level)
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
