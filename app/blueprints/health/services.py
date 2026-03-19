"""Utility helpers for macro math and quick coaching notes."""

def macro_targets(weight_lbs: float, goal: str = "recomp") -> dict:
    if goal == "cut":
        calories = weight_lbs * 10
        protein = weight_lbs * 1.0
    elif goal == "bulk":
        calories = weight_lbs * 15
        protein = weight_lbs * 0.9
    else:
        calories = weight_lbs * 12
        protein = weight_lbs * 0.9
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
