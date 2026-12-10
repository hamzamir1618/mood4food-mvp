"""A signed-in user's saved dietary constraints, applied to every query."""

from accounts.models import DietaryProfile


def apply_dietary_profile(intent: dict, dietary: DietaryProfile) -> dict:
    """
    Adds the profile's hard constraints to a parsed query. It only ever adds: nothing
    typed in a query can loosen a saved allergy, diet or halal requirement.
    """
    merged = dict(intent)
    asked = {str(a).strip().lower() for a in intent.get("allergens_pruned") or []}
    merged["allergens_pruned"] = sorted((asked - {""}) | set(dietary.allergies))
    merged["is_vegan"] = bool(intent.get("is_vegan")) or dietary.diet == "vegan"
    merged["is_vegetarian"] = bool(intent.get("is_vegetarian")) or dietary.diet in (
        "vegetarian",
        "vegan",
    )
    merged["is_halal"] = bool(intent.get("is_halal")) or dietary.halal_only
    # What the profile added, so the walkthrough can say where it came from: "halal" read off
    # a saved profile isn't something the words said.
    added = [f"no {a}" for a in sorted(set(dietary.allergies) - asked)]
    if merged["is_vegan"] and not intent.get("is_vegan"):
        added.append("vegan")
    elif merged["is_vegetarian"] and not intent.get("is_vegetarian"):
        added.append("vegetarian")
    if merged["is_halal"] and not intent.get("is_halal"):
        added.append("halal")
    merged["from_profile"] = sorted({*(intent.get("from_profile") or []), *added})
    return merged
