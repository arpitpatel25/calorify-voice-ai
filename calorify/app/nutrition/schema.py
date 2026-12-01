"""
Nutrition module schemas — event, memory, and supporting models.

Collection: ``CalorieEvent``   Module: ``nutrition``
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class MealType(str, Enum):
    """Recognised meal types for nutrition events.

    `drink` and `supplement` exist so users can log a single coffee /
    beer / protein shake without it landing under "Other" — and so
    the food-analysis LLM gets a useful context hint when the dish
    list is a single beverage rather than a full plate.
    """

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"
    PRE_WORKOUT = "pre_workout"
    POST_WORKOUT = "post_workout"
    DRINK = "drink"
    SUPPLEMENT = "supplement"
    OTHER = "other"


class MealContext(str, Enum):
    """Where / how the meal was prepared."""

    HOME_COOKED = "home_cooked"
    RESTAURANT = "restaurant"
    TAKEOUT = "takeout"
    MEAL_PREP = "meal_prep"
    ON_THE_GO = "on_the_go"


class EatingSpeed(str, Enum):
    """Pace of eating during the meal."""

    SLOW = "slow"
    NORMAL = "normal"
    FAST = "fast"


class WhoWith(str, Enum):
    """Social context during the meal."""

    ALONE = "alone"
    FAMILY = "family"
    FRIENDS = "friends"
    COWORKERS = "coworkers"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class FoodItem(BaseModel):
    """A single food item within a nutrition event."""

    food_name: str
    local_name: Optional[str] = None
    brand_name: Optional[str] = None
    possible_dishes: List[str] = Field(default_factory=list)
    major_ingredients: List[str] = Field(default_factory=list)
    calories_per_100g: Optional[float] = None
    quantity_in_grams: Optional[float] = None
    quantity: Optional[str] = None
    calories: Optional[float] = None
    protein_g: Optional[float] = None
    carbs_g: Optional[float] = None
    fat_g: Optional[float] = None
    fiber_g: Optional[float] = None
    preparation_method: List[str] = Field(default_factory=list)
    problematic_ingredients: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    # Tags filled in by the food-analysis LLM (Step 3) to mark dishes
    # that should also be recorded in other modules. Drives the
    # nutrition processor's _emit_derived_events fan-out:
    #   "caffeine"   -> CaffeineEvent  (uses caffeine_* fields below)
    #   "alcohol"    -> AlcoholEvent   (uses alcohol_* fields below)
    #   "supplement" -> SupplementEvent (uses supplement_* fields below)
    # Empty list = the dish is just food, no derived events.
    # Restricted vocabulary lives on LLMDish.effect_tags (Literal). The
    # persisted FoodItem stays a free list[str] for forward compatibility.
    effect_tags: List[str] = Field(default_factory=list)

    # Per-tag detail fields populated by the LLM in lockstep with effect_tags.
    # These are persisted on the FoodItem so the meal detail screen can show
    # "Cappuccino · 75mg caffeine · medium" without re-querying anything,
    # AND so the nutrition processor's fan-out has structured data to copy
    # into the derived CaffeineEvent / AlcoholEvent / SupplementEvent rows.
    # All Optional — null when the dish doesn't carry that tag.
    caffeine_mg: Optional[float] = None
    caffeine_source: Optional[str] = None       # CaffeineSource enum value
    caffeine_size: Optional[str] = None         # CaffeineSize enum value
    alcohol_drink_type: Optional[str] = None    # DrinkType enum value
    alcohol_size: Optional[str] = None          # DrinkSize enum value
    alcohol_abv_percent: Optional[float] = None
    alcohol_quantity: Optional[int] = None
    supplement_dosage: Optional[str] = None
    supplement_brand: Optional[str] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class ProcessingStatus(str, Enum):
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class NutritionEvent(BaseEvent):
    """Nutrition-specific event stored in the ``CalorieEvent`` collection."""

    module: ModuleName = ModuleName.NUTRITION

    # Core meal fields
    meal_type: MealType = MealType.OTHER
    meal_time: Optional[str] = None
    meal_description: Optional[str] = None
    foods: List[FoodItem] = Field(default_factory=list)

    # Macro totals
    total_calories: Optional[float] = None
    total_protein_g: Optional[float] = None
    total_carbs_g: Optional[float] = None
    total_fat_g: Optional[float] = None

    # Hunger / satiety (1-10 scale)
    hunger_before: Optional[int] = Field(default=None, ge=1, le=10)
    satiety_after: Optional[int] = Field(default=None, ge=1, le=10)

    # Context
    meal_context: Optional[MealContext] = None
    eating_speed: Optional[EatingSpeed] = None
    who_with: Optional[WhoWith] = None

    notes: Optional[str] = None

    # Image fields
    images: List[str] = Field(default_factory=list)

    # Processing fields
    processing_status: ProcessingStatus = ProcessingStatus.COMPLETED
    processing_started_at: Optional[datetime] = None
    processing_completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    # Analysis metadata
    is_food: Optional[bool] = None
    meal_name: Optional[str] = None
    user_instructions: Optional[str] = None

    # Raw LLM analysis (for debugging)
    raw_analysis: Optional[dict] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        data["meal_type"] = self.meal_type.value
        if self.meal_context is not None:
            data["meal_context"] = self.meal_context.value
        if self.eating_speed is not None:
            data["eating_speed"] = self.eating_speed.value
        if self.who_with is not None:
            data["who_with"] = self.who_with.value
        data["processing_status"] = self.processing_status.value
        return data


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class MealTimingBaselines(BaseModel):
    """Usual meal timing baselines."""

    breakfast_usual: Optional[str] = None
    lunch_usual: Optional[str] = None
    dinner_usual: Optional[str] = None
    late_dinner_threshold: Optional[str] = None


class NutritionBaselines(BaseModel):
    """Computed baseline metrics for a user's nutrition history."""

    meal_timing: MealTimingBaselines = Field(default_factory=MealTimingBaselines)
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory — templates
# ---------------------------------------------------------------------------


class TemplateStatus(str, Enum):
    """Lifecycle status of a meal template."""

    ESTABLISHED = "established"
    EMERGING = "emerging"
    FADING = "fading"


class TemplateItem(BaseModel):
    """A single food item within a meal template, with typical quantities."""

    food_name: str
    typical_quantity: Optional[str] = None
    typical_calories: Optional[float] = None


class MealTemplate(BaseModel):
    """A recurring meal template the user frequently logs."""

    items: List[TemplateItem] = Field(default_factory=list)
    last_seen: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[TemplateStatus] = None


class WorkoutMealTemplate(MealTemplate):
    """Meal template for pre/post workout meals with timing info."""

    timing_before_workout: Optional[str] = None
    timing_after_workout: Optional[str] = None


class NutritionTemplates(BaseModel):
    """Recurring meal templates for a user."""

    usual_breakfast: MealTemplate = Field(default_factory=MealTemplate)
    usual_lunch: MealTemplate = Field(default_factory=MealTemplate)
    usual_dinner: MealTemplate = Field(default_factory=MealTemplate)
    usual_pre_workout: WorkoutMealTemplate = Field(default_factory=WorkoutMealTemplate)
    usual_post_workout: WorkoutMealTemplate = Field(default_factory=WorkoutMealTemplate)


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class NutritionEventLLMResponse(BaseModel):
    """LLM extraction schema for nutrition events."""

    event_date: datetime
    meal_type: MealType = MealType.OTHER
    meal_time: Optional[str] = None
    meal_description: Optional[str] = None
    foods: List[FoodItem] = Field(default_factory=list)
    total_calories: Optional[float] = None
    total_protein_g: Optional[float] = None
    total_carbs_g: Optional[float] = None
    total_fat_g: Optional[float] = None
    hunger_before: Optional[int] = None
    satiety_after: Optional[int] = None
    meal_context: Optional[MealContext] = None
    eating_speed: Optional[EatingSpeed] = None
    who_with: Optional[WhoWith] = None
    notes: Optional[str] = None


class NutritionMemory(BaseModuleMemory):
    """Persistent memory document for the nutrition module."""

    module: ModuleName = ModuleName.NUTRITION
    baselines: NutritionBaselines = Field(default_factory=NutritionBaselines)
    templates: NutritionTemplates = Field(default_factory=NutritionTemplates)
