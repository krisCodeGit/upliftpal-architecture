"""Utility helpers for macro math and quick coaching notes."""

def _normalize_activity_level(activity_level: str | None) -> str:
    normalized = (activity_level or "").strip().lower()
    if normalized in {"low", "beginner", "novice"}:
        return "beginner"
    if normalized in {"mid", "medium", "intermediate"}:
        return "intermediate"
    if normalized in {"high", "advanced", "athlete"}:
        return "advanced"
    return "intermediate"


def macro_targets(weight_lbs: float, goal: str = "recomp", activity_level: str | None = None) -> dict:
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

def hydration_tip(goal: str) -> str:
    tips = {
        "cut": "Water before meals helps more than you think. Aim for a glass before each one.",
        "bulk": "Extra water around training helps your body use those carbs. Keep a bottle close.",
        "recomp": "A glass of water before meals does two things — curbs hunger and improves digestion.",
    }
    return tips.get(goal, "Staying hydrated is the easiest performance hack most people skip.")

def physique_insight(goal: str, has_photo: bool) -> str:
    base = {
        "recomp": "Hit your protein. Don't overthink the rest. That's where most progress comes from.",
        "cut": "Protein keeps you full. Carbs fuel your movement. Fats keep things steady.",
        "bulk": "You don't need perfect numbers. You need repeatable days.",
    }.get(goal, "Consistency beats precision here. Get close, repeat daily — that's what works.")
    if has_photo:
        base = "Photo received. " + base + " AI vision cues will refine macro targets in the next release."
    return base
