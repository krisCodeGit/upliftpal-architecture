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
        "cut": "Stay within 0.7oz of water per lb bodyweight—electrolytes before afternoon cardio.",
        "bulk": "Aim for 0.6oz per lb plus 16oz around training to support glycogen storage.",
        "recomp": "Track 0.65oz per lb; sip 8oz before meals to manage appetite.",
    }
    return tips.get(goal, "Keep hydration steady at roughly 0.65oz per lb bodyweight.")

def physique_insight(goal: str, has_photo: bool) -> str:
    base = {
        "recomp": "Blend resistance work with NEAT walks to lean out without losing muscle.",
        "cut": "Prioritize protein and refeed windows around heavy lifts to keep definition.",
        "bulk": "Stay in a slight surplus and push progressive overload on compound lifts.",
    }.get(goal, "Stay consistent with protein, fiber, and hydration to support your goal.")
    if has_photo:
        base = "Photo received. " + base + " AI vision cues will refine macro targets in the next release."
    return base
