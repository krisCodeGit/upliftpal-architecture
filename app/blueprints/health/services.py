"""Utility helpers for macro math and quick coaching notes."""

LB_PER_KG = 2.2046226218


def normalize_weight_unit(unit: str | None) -> str:
    normalized = (unit or "").strip().lower()
    return "kg" if normalized == "kg" else "lb"


def weight_unit_label(unit: str | None) -> str:
    return "kg" if normalize_weight_unit(unit) == "kg" else "lbs"


def convert_weight_to_lbs(weight_value: float | None, unit: str | None) -> float | None:
    if weight_value is None:
        return None
    return weight_value * LB_PER_KG if normalize_weight_unit(unit) == "kg" else weight_value


def convert_weight_from_lbs(weight_lbs: float | None, unit: str | None) -> float | None:
    if weight_lbs is None:
        return None
    return weight_lbs / LB_PER_KG if normalize_weight_unit(unit) == "kg" else weight_lbs


def format_weight_value(weight_lbs: float | None, unit: str | None) -> str:
    display_value = convert_weight_from_lbs(weight_lbs, unit)
    if display_value is None:
        return ""
    return f"{round(display_value, 1):g}"


def resolve_macro_weight_lbs(
    current_weight_lbs: float | None,
    target_weight_lbs: float | None,
    goal: str = "recomp",
) -> float | None:
    current = current_weight_lbs if current_weight_lbs and current_weight_lbs > 0 else None
    target = target_weight_lbs if target_weight_lbs and target_weight_lbs > 0 else None
    if current and target:
        if goal == "cut":
            return current * 0.75 + target * 0.25
        if goal == "bulk":
            return current * 0.6 + target * 0.4
        return (current + target) / 2
    return current or target

def _normalize_activity_level(activity_level: str | None) -> str:
    normalized = (activity_level or "").strip().lower()
    if normalized in {"low", "beginner", "novice"}:
        return "beginner"
    if normalized in {"mid", "medium", "intermediate"}:
        return "intermediate"
    if normalized in {"high", "advanced", "athlete"}:
        return "advanced"
    return "intermediate"


def macro_targets(weight_lbs: float | None, goal: str = "recomp", activity_level: str | None = None) -> dict:
    activity = _normalize_activity_level(activity_level)
    calorie_map = {
        "cut": {"beginner": 10.0, "intermediate": 11.0, "advanced": 12.0},
        "recomp": {"beginner": 12.0, "intermediate": 13.0, "advanced": 14.0},
        "bulk": {"beginner": 14.0, "intermediate": 15.0, "advanced": 16.0},
    }
    protein_map = {
        "cut": {"beginner": 1.0, "intermediate": 1.0, "advanced": 1.05},
        "recomp": {"beginner": 0.9, "intermediate": 0.95, "advanced": 1.0},
        "bulk": {"beginner": 0.9, "intermediate": 0.95, "advanced": 1.0},
    }
    estimated_calorie_map = {
        "cut": {"beginner": 1800, "intermediate": 2000, "advanced": 2200},
        "recomp": {"beginner": 2000, "intermediate": 2250, "advanced": 2500},
        "bulk": {"beginner": 2300, "intermediate": 2550, "advanced": 2800},
    }
    estimated_protein_map = {
        "cut": {"beginner": 150, "intermediate": 165, "advanced": 180},
        "recomp": {"beginner": 145, "intermediate": 160, "advanced": 175},
        "bulk": {"beginner": 150, "intermediate": 165, "advanced": 180},
    }
    if weight_lbs is None or weight_lbs <= 0:
        calories = estimated_calorie_map.get(goal, estimated_calorie_map["recomp"])[activity]
        protein = estimated_protein_map.get(goal, estimated_protein_map["recomp"])[activity]
    else:
        calories = weight_lbs * calorie_map.get(goal, calorie_map["recomp"])[activity]
        protein = weight_lbs * protein_map.get(goal, protein_map["recomp"])[activity]
    fats = 0.3 * calories / 9
    carbs = (calories - (protein*4 + fats*9)) / 4
    return {
        "calories": round(calories),
        "protein_g": round(protein),
        "fats_g": round(fats),
        "carbs_g": round(carbs),
    }


def nutrition_estimate_note(weight_lbs: float | None) -> str:
    if weight_lbs is not None and weight_lbs > 0:
        return ""
    return "Starting estimate based on your goal and activity level until you add a current or target weight."

def nutrition_goal_guidance(goal: str) -> str:
    guidance = {
        "cut": (
            'Target a weight loss of 1-2 lbs (0.5-1 kg) per week. Measure your weight weekly and '
            'plan on reducing intake by 500-750 calories per day. Increase daily activity when you can, '
            'and if you are too busy for the gym or feeling off, try <a href="#workout" class="link-accent">simple 15-minute workouts</a> with no equipment needed.'
        ),
        "recomp": (
            'Aim to keep your weight mostly steady while body composition improves. Keep calories close '
            'to maintenance, adjust by 100-250 calories if progress stalls, and keep protein high. Add more '
            'daily movement when you can. If you are too busy for the gym or feeling off, try <a href="#workout" class="link-accent">simple 15-minute workouts</a> with no equipment needed.'
        ),
        "bulk": (
            'Aim to gain about 0.25-0.75 lbs (0.1-0.3 kg) per week. Plan on adding 200-300 calories per day, '
            'keep protein consistent, and track weight weekly so the gain stays productive. Use '
            '<a href="#workout" class="link-accent">simple 15-minute workouts</a> to keep training momentum when time is tight or you cannot make it to the gym.'
        ),
    }
    return guidance.get(
        goal,
        guidance["recomp"],
    )

def physique_insight(goal: str, has_photo: bool) -> str:
    base = {
        "recomp": "Hit your protein. Don't overthink the rest. That's where most progress comes from.",
        "cut": "Protein keeps you full. Carbs fuel your movement. Fats keep things steady.",
        "bulk": "You don't need perfect numbers. You need repeatable days.",
    }.get(goal, "Consistency beats precision here. Get close, repeat daily — that's what works.")
    if has_photo:
        base = "Photo received. " + base + " AI vision cues will refine macro targets in the next release."
    return base
