from typing import List, Literal, Optional

from pydantic import BaseModel, Field


# Step 0 — Dish Identification

class IdentifiedDish(BaseModel):
    dish_name: str = Field(..., description="Name of the identified dish")
    confidence: str = Field(..., description="Confidence level: high, medium, or low")
    quadrant_location: str = Field(..., description="Which quadrant(s) the dish appears in: top-left, top-right, bottom-left, bottom-right, or multiple")


class DishIdentificationResponse(BaseModel):
    is_food: bool = Field(..., description="Whether the images contain food")
    identified_dishes: List[IdentifiedDish] = Field(..., description="List of dishes identified across all quadrant images")


# Step 0.5 — Brand Detection

class DishBrandInfo(BaseModel):
    dish_name: str = Field(..., description="Name of the dish as identified")
    is_branded: bool = Field(..., description="Whether this is a branded/packaged food item")
    brand_name: Optional[str] = Field(None, description="The brand name if is_branded is True (e.g., 'Coca-Cola', 'McDonald\\'s', 'Amul', 'Lay\\'s')")


class BrandDetectionResult(BaseModel):
    dishes: List[DishBrandInfo] = Field(..., description="Brand detection results for each dish")
    has_branded_items: bool = Field(..., description="Whether any dish in the meal is a branded item")


# Step 1 — Image Dish Response

class LLMDishResponse(BaseModel):
    dish_name: str = Field(..., description="Name of the dish")
    calorie_per_100_grams: float = Field(..., description="Calories per 100 grams of the dish")
    quantity_min_grams: float = Field(..., description="Minimum estimated quantity in grams")
    quantity_max_grams: float = Field(..., description="Maximum estimated quantity in grams")
    description: str = Field(..., description="Detailed description of the dish")
    quantity_breakdown: Optional[str] = Field(None, description="Step-by-step component breakdown showing how quantity was calculated")
    calorie_breakdown: Optional[str] = Field(None, description="Component-by-component calorie calculation showing weighted average")


class LLMDishResponseList(BaseModel):
    is_food: bool = Field(..., description="Whether the image contains food")
    reference_object: Optional[str] = Field(None, description="Which object used as reference")
    dishes: List[LLMDishResponse] = Field(..., description="List of dishes identified")


# Step 1/1.5 — Quantity Correction

class CorrectedDish(BaseModel):
    dish_name: str = Field(..., description="Name of the dish")
    calorie_per_100_grams: float = Field(..., description="Calories per 100 grams of the dish")
    quantity_min_grams: float = Field(..., description="Corrected minimum quantity in grams")
    quantity_max_grams: float = Field(..., description="Corrected maximum quantity in grams")
    description: str = Field(..., description="Detailed description of the dish")
    correction_applied: bool = Field(..., description="Whether correction was needed and applied")
    correction_reason: Optional[str] = Field(None, description="Brief explanation if correction was applied")
    quantity_breakdown: Optional[str] = Field(None, description="Step-by-step component breakdown showing how quantity was calculated")
    calorie_breakdown: Optional[str] = Field(None, description="Component-by-component calorie calculation showing weighted average")


class CorrectedDishList(BaseModel):
    is_food: bool = Field(..., description="Whether the image contains food")
    dishes: List[CorrectedDish] = Field(..., description="List of corrected dishes")


# Step 2.5 — Macro Calculation

class MacroNutrients(BaseModel):
    protein: float = Field(..., description="Protein in grams")
    carbohydrates: float = Field(..., description="Carbohydrates in grams")
    fats: float = Field(..., description="Fats in grams")


class DishForMacroCalculation(BaseModel):
    dish_name: str = Field(..., description="Name of the dish")
    calorie_per_100_grams: float = Field(..., description="Calories per 100 grams of the dish")
    quantity_in_grams: float = Field(..., description="Single quantity value in grams")
    description: str = Field(..., description="Detailed description of the dish")
    quantity_breakdown: Optional[str] = Field(None, description="Component breakdown showing how quantity was calculated")
    calorie_breakdown: Optional[str] = Field(None, description="Component-by-component calorie calculation")


class Step2_5Input(BaseModel):
    is_food: bool = Field(..., description="Whether the image contains food")
    dishes: List[DishForMacroCalculation] = Field(..., description="List of dishes for macro calculation")


class DishWithMacros(BaseModel):
    dish_name: str = Field(..., description="Name of the dish")
    calorie_per_100_grams: float = Field(..., description="Calories per 100 grams of the dish")
    quantity_in_grams: float = Field(..., description="Quantity in grams")
    description: str = Field(..., description="Detailed description of the dish")
    dish_macronutrients: MacroNutrients = Field(..., description="Calculated macronutrients for this dish")
    total_calories: float = Field(..., description="Total calories for this specific dish")
    macro_calculation_reasoning: str = Field(..., description="Detailed explanation of how macros were calculated")


class Step2_5Output(BaseModel):
    is_food: bool = Field(..., description="Whether the image contains food")
    dishes: List[DishWithMacros] = Field(..., description="List of dishes with calculated macros")


# Step 3 — Final Output (LLMMeal)

class LLMMacroNutrients(BaseModel):
    protein: float = Field(..., description="Protein in grams")
    carbohydrates: float = Field(..., description="Carbohydrates in grams")
    fats: float = Field(..., description="Fats in grams")


class LLMDish(BaseModel):
    name: str = Field(..., description="Name of the dish")
    local_name: Optional[str] = Field(None, description="Local or regional name of the dish")
    brand_name: Optional[str] = Field(None, description="Brand name if this is a branded/packaged food item")
    possible_dishes: List[str] = Field(default_factory=list, description="List of possible alternative dishes")
    major_ingredients: List[Literal[
        "pulses", "refined_grains", "whole_grains", "sweeteners",
        "milk_products", "meats", "seafood", "eggs", "nuts",
        "oils", "palm_oil", "fruits", "vegetables",
        "healthy_vegetables", "unhealthy_vegetables"
    ]] = Field(default_factory=list, description="List of major ingredients")
    calories_per_100g: float = Field(..., description="Calories per 100g of the dish")
    quantity_in_grams: float = Field(..., description="Quantity in grams")
    nos: Optional[str] = Field(None, description="Number of items/pieces")
    total_calories: float = Field(..., description="Total calories for this dish")
    preparation_method: List[Literal[
        "steaming", "boiling", "pressure_cooking", "grilling",
        "baking", "sauteing", "stir_frying", "deep_frying", "others"
    ]] = Field(default_factory=list, description="List of preparation methods")
    problematic_ingredients: List[Literal[
        "excess_sugar", "sweeteners", "trans_fats", "refined_wheat_flour",
        "artificial_colors", "preservatives", "palm_oil", "artificial_flavors",
        "processed_foods", "excess_white_rice", "excess_oil", "starch"
    ]] = Field(default_factory=list, description="List of problematic ingredients")
    # Effect tags drive the nutrition processor's fan-out to the
    # caffeine/alcohol/supplements modules. Restricted Literal so the
    # LLM can't invent garbage values. Add to this list ONLY if you
    # also add a matching branch in nutrition/processor.py::_emit_derived_events.
    effect_tags: List[Literal[
        "caffeine", "alcohol", "supplement"
    ]] = Field(
        default_factory=list,
        description=(
            "Tags marking the dish for cross-module event creation. "
            "Use 'caffeine' for any drink containing caffeine "
            "(coffee, tea, chai, espresso, latte, cappuccino, matcha, "
            "energy drinks, cold brew, iced coffee, green/black tea, cola). "
            "Use 'alcohol' for any drink containing alcohol "
            "(beer, wine, whiskey, vodka, rum, gin, cocktails, spirits). "
            "Use 'supplement' for ANY dietary supplement: protein shakes "
            "(whey, casein, plant-based), creatine, fish oil, multivitamins, "
            "vitamin D, magnesium, pre-workout, BCAAs, electrolyte mixes, etc. "
            "NOT regular high-protein food (chicken, eggs, paneer) — those "
            "are food, not supplements. "
            "Use [] if none apply. Be conservative — if unsure, leave empty."
        ),
    )

    # ----- Caffeine details (fill ONLY when 'caffeine' in effect_tags) -----
    # The LLM is the source of truth — these enums match the CaffeineEvent
    # schema exactly. Adding a value here means also adding to CaffeineSource
    # / CaffeineSize in calorify/app/caffeine/schema.py.
    caffeine_mg: Optional[float] = Field(
        None,
        description=(
            "Estimated caffeine content in milligrams. Fill ONLY when "
            "effect_tags includes 'caffeine'. Use your best estimate. "
            "Reference values: espresso shot ~63mg, double espresso ~125mg, "
            "drip coffee 8oz ~95mg, drip coffee 12oz ~140mg, "
            "cappuccino ~75mg, latte ~75mg, americano ~95mg, "
            "black tea 8oz ~47mg, green tea 8oz ~28mg, matcha latte ~70mg, "
            "Red Bull 8.4oz ~80mg, Monster 16oz ~160mg, "
            "cola 12oz ~34mg, Diet Coke 12oz ~46mg, "
            "caffeinated pre-workout ~150-300mg. "
            "null when the dish does not contain caffeine."
        ),
    )
    caffeine_source: Optional[Literal[
        "coffee", "espresso", "tea", "energy_drink", "pre_workout", "soda", "other"
    ]] = Field(
        None,
        description=(
            "Source category for the caffeinated drink. Fill ONLY when "
            "effect_tags includes 'caffeine'. Pick the closest match. "
            "'coffee' for drip/filter/cold-brew/americano/cappuccino/latte/mocha. "
            "'espresso' for straight espresso shots / double shots. "
            "'tea' for black/green/oolong/chai/matcha/herbal-with-caffeine. "
            "'energy_drink' for Red Bull, Monster, Celsius, Bang, etc. "
            "'pre_workout' for pre-workout supplement powders that contain caffeine. "
            "'soda' for Coca-Cola, Pepsi, Diet Coke, Mountain Dew, etc. "
            "'other' as last resort."
        ),
    )
    caffeine_size: Optional[Literal[
        "small", "medium", "large", "xl"
    ]] = Field(
        None,
        description=(
            "Drink size bucket. Fill ONLY when effect_tags includes 'caffeine'. "
            "Reference: 'small' = up to 8oz / 240ml (single espresso, small mug), "
            "'medium' = 8-12oz / 240-355ml (regular coffee cup, tall Starbucks), "
            "'large' = 12-16oz / 355-475ml (mug, grande Starbucks), "
            "'xl' = 16oz+ / 475ml+ (venti, trenta, large takeaway). "
            "Use your best judgement from the photo or description; null if unsure."
        ),
    )

    # ----- Alcohol details (fill ONLY when 'alcohol' in effect_tags) -----
    # Map 1:1 to AlcoholEvent.drinks[].drink_type / size / abv_percent / quantity.
    alcohol_drink_type: Optional[Literal[
        "beer", "wine", "spirits", "cocktail", "other"
    ]] = Field(
        None,
        description=(
            "Type of alcoholic drink. Fill ONLY when effect_tags includes 'alcohol'. "
            "'beer' for beer/lager/ale/IPA/stout/cider. "
            "'wine' for red/white/rosé/sparkling/champagne/prosecco. "
            "'spirits' for whiskey/vodka/rum/gin/tequila/brandy/bourbon (neat or with mixer). "
            "'cocktail' for mixed drinks (margarita, mojito, martini, espresso martini). "
            "'other' as last resort."
        ),
    )
    alcohol_size: Optional[Literal[
        "standard", "pint", "large", "shot", "glass", "bottle"
    ]] = Field(
        None,
        description=(
            "Serving size. Fill ONLY when effect_tags includes 'alcohol'. "
            "'shot' for ~30-45ml spirit shots, "
            "'glass' for a wine glass (~150ml), "
            "'standard' for a standard serving (~330ml beer / 150ml wine), "
            "'pint' for a pint of beer (~500ml), "
            "'large' for a large serving (>500ml), "
            "'bottle' for a full bottle. "
            "Use your best judgement; null if unsure."
        ),
    )
    alcohol_abv_percent: Optional[float] = Field(
        None,
        description=(
            "Estimated ABV (alcohol by volume) percentage. Fill ONLY when "
            "effect_tags includes 'alcohol'. Reference: lager ~5%, IPA ~6.5%, "
            "stout ~5-7%, wine ~12-14%, champagne ~12%, spirits ~40%, "
            "cocktail ~10-15% (varies)."
        ),
    )
    alcohol_quantity: Optional[int] = Field(
        None,
        description=(
            "How many drinks of this type. Fill ONLY when effect_tags includes "
            "'alcohol'. Default 1 if unsure. e.g. '2 pints of beer' → 2."
        ),
    )

    # ----- Supplement details (fill ONLY when 'supplement' in effect_tags) -----
    # supplement_name comes from the dish's `name` field already.
    # protein_g comes from dish_macronutrients.protein already.
    supplement_dosage: Optional[str] = Field(
        None,
        description=(
            "Free-text dosage of the supplement. Fill ONLY when effect_tags "
            "includes 'supplement'. e.g. '5g', '1 scoop', '1000mg', "
            "'1 capsule', '2 tablets', '30g'. Mirror what's on the label or "
            "what the user said."
        ),
    )
    supplement_brand: Optional[str] = Field(
        None,
        description=(
            "Brand name if visible/known. Fill ONLY when effect_tags includes "
            "'supplement'. e.g. 'Optimum Nutrition', 'MyProtein', 'Now Foods'. "
            "null if not identifiable."
        ),
    )

    dish_macronutrients: LLMMacroNutrients = Field(..., description="Different macronutrients for the dish")


class LLMMeal(BaseModel):
    is_food: bool = Field(..., description="Whether the image contains food")
    dishes: Optional[List[LLMDish]] = Field(None, description="List of dishes identified")
    total_meal_calories: Optional[float] = Field(None, description="Total calories for the meal")
    total_macronutrients: LLMMacroNutrients = Field(..., description="Different macronutrients for the meal")
    meal_name: Optional[str] = Field(None, description="Overall name for the complete meal")
    # The LLM picks the most appropriate meal_type from the dish list +
    # context. The processor uses this to OVERRIDE whatever the client
    # sent (or defaulted to). If null, the client's value stands.
    # Drives home-screen grouping and downstream analytics.
    meal_type: Optional[Literal[
        "breakfast", "lunch", "dinner", "snack",
        "pre_workout", "post_workout",
        "drink", "supplement", "other",
    ]] = Field(
        None,
        description=(
            "The most appropriate meal type. Pick based on the dish list:\n"
            "- 'drink' if the meal is ONLY beverages (coffee, tea, juice, soda, "
            "energy drink, alcoholic drink, smoothie eaten as a drink not a meal). "
            "Use this even for caffeinated/alcoholic drinks.\n"
            "- 'supplement' if the meal is ONLY dietary supplements (protein shake, "
            "creatine, vitamins, fish oil, pre-workout, electrolyte mix). NOT regular "
            "high-protein food like chicken or eggs.\n"
            "- 'breakfast' / 'lunch' / 'dinner' / 'snack' for regular food meals "
            "(use the dish list to infer; e.g. eggs+toast=breakfast, biryani=lunch/dinner, "
            "single cookie=snack).\n"
            "- 'pre_workout' / 'post_workout' if the user/context indicates this.\n"
            "- 'other' as a last resort.\n"
            "Always set this — it should never be null."
        ),
    )
