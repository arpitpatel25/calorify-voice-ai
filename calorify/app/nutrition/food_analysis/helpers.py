"""
Food analysis helpers — meal totals calculation and data conversion.
"""

from __future__ import annotations

import base64
import io
import logging
from typing import Any

from calorify.app.nutrition.schema import FoodItem

logger = logging.getLogger(__name__)


def calculate_meal_totals(dishes: list[Any]) -> dict:
    """Calculate meal totals programmatically from per-dish data.

    Overrides LLM-calculated totals for consistency.
    Uses: quantity_in_grams * calorie_per_100_grams / 100 for calories.
    Sums macronutrients from dish_macronutrients.
    """
    total_calories = 0.0
    total_protein = 0.0
    total_carbs = 0.0
    total_fats = 0.0

    for dish in dishes:
        # Handle both attribute access (Pydantic) and dict access
        cal_per_100 = _get(dish, "calorie_per_100_grams") or _get(dish, "calories_per_100g") or 0
        qty = _get(dish, "quantity_in_grams") or 0
        dish_cal = (cal_per_100 * qty) / 100 if cal_per_100 and qty else 0
        total_calories += dish_cal

        macros = _get(dish, "dish_macronutrients")
        if macros:
            total_protein += _get(macros, "protein") or 0
            total_carbs += _get(macros, "carbohydrates") or 0
            total_fats += _get(macros, "fats") or 0

    return {
        "total_calories": round(total_calories, 1),
        "total_protein": round(total_protein, 1),
        "total_carbohydrates": round(total_carbs, 1),
        "total_fats": round(total_fats, 1),
    }


def convert_llm_meal_to_event_data(llm_meal) -> tuple[list[FoodItem], dict]:
    """Convert V1-style LLMMeal output to V2 FoodItem list + totals dict.

    Field mapping (LLMDish -> FoodItem):
        name                  -> food_name
        local_name            -> local_name
        brand_name            -> brand_name
        possible_dishes       -> possible_dishes
        major_ingredients     -> major_ingredients
        calories_per_100g     -> calories_per_100g
        quantity_in_grams     -> quantity_in_grams
        nos                   -> quantity
        total_calories        -> calories
        dish_macronutrients.protein       -> protein_g
        dish_macronutrients.carbohydrates -> carbs_g
        dish_macronutrients.fats          -> fat_g
        preparation_method    -> preparation_method
        problematic_ingredients -> problematic_ingredients
        effect_tags           -> effect_tags
    """
    foods = []
    for dish in (llm_meal.dishes or []):
        macros = dish.dish_macronutrients
        foods.append(FoodItem(
            food_name=dish.name,
            local_name=getattr(dish, "local_name", None),
            brand_name=getattr(dish, "brand_name", None),
            possible_dishes=getattr(dish, "possible_dishes", []),
            major_ingredients=[str(i) for i in getattr(dish, "major_ingredients", [])],
            calories_per_100g=dish.calories_per_100g,
            quantity_in_grams=dish.quantity_in_grams,
            quantity=getattr(dish, "nos", None),
            calories=dish.total_calories,
            protein_g=macros.protein if macros else None,
            carbs_g=macros.carbohydrates if macros else None,
            fat_g=macros.fats if macros else None,
            preparation_method=[str(m) for m in getattr(dish, "preparation_method", [])],
            problematic_ingredients=[str(p) for p in getattr(dish, "problematic_ingredients", [])],
            effect_tags=[str(t) for t in getattr(dish, "effect_tags", [])],
            # Per-tag detail fields the LLM fills in lockstep with effect_tags
            caffeine_mg=getattr(dish, "caffeine_mg", None),
            caffeine_source=getattr(dish, "caffeine_source", None),
            caffeine_size=getattr(dish, "caffeine_size", None),
            alcohol_drink_type=getattr(dish, "alcohol_drink_type", None),
            alcohol_size=getattr(dish, "alcohol_size", None),
            alcohol_abv_percent=getattr(dish, "alcohol_abv_percent", None),
            alcohol_quantity=getattr(dish, "alcohol_quantity", None),
            supplement_dosage=getattr(dish, "supplement_dosage", None),
            supplement_brand=getattr(dish, "supplement_brand", None),
        ))

    totals = calculate_meal_totals(llm_meal.dishes or [])
    return foods, totals


def crop_image_into_halves(image_base64: str) -> tuple[str, str]:
    """Crop a base64 image into left and right halves.

    Used for Step 0 dish identification -- analyzing cropped sections
    helps identify individual dishes in a multi-dish photo.

    Returns (left_half_base64, right_half_base64).

    Raises on PIL failure rather than silently falling back to the original
    base64 — matching V1's ``crop_image_into_halves`` behavior in
    ``src/routes/calorie_events_v2/process_calorie_event_v7.py``. The old
    silent fallback hid the "not a valid image" bug because non-JPEG bytes
    would sail through unmodified and only OpenAI would notice.
    """
    from PIL import Image

    img_bytes = base64.b64decode(image_base64)
    try:
        img = Image.open(io.BytesIO(img_bytes))
    except Exception as exc:
        logger.error(
            "[FOOD-ANALYSIS] crop_image_into_halves: PIL cannot open bytes "
            "(len=%d, first8=%s): %s",
            len(img_bytes),
            img_bytes[:8].hex() if img_bytes else "<empty>",
            exc,
        )
        raise

    width, height = img.size
    mid = width // 2

    left = img.crop((0, 0, mid, height))
    right = img.crop((mid, 0, width, height))

    # Resize back to original dimensions for better analysis
    left = left.resize((width, height), Image.LANCZOS)
    right = right.resize((width, height), Image.LANCZOS)

    left_buf = io.BytesIO()
    left.save(left_buf, format="JPEG", quality=85)
    left_b64 = base64.b64encode(left_buf.getvalue()).decode()

    right_buf = io.BytesIO()
    right.save(right_buf, format="JPEG", quality=85)
    right_b64 = base64.b64encode(right_buf.getvalue()).decode()

    return left_b64, right_b64


def _get(obj: Any, attr: str) -> Any:
    """Get attribute from object or dict."""
    if isinstance(obj, dict):
        return obj.get(attr)
    return getattr(obj, attr, None)
