"""
Food Analysis Service — multi-step LLM pipeline for nutritional analysis.

Ported from V1's process_calorie_event_v7.py. Shared across all modalities:
image, text, and voice.

Pipeline steps:
- Step 0: Dish identification from images (vision) -- image path only
- Step 0.5: Brand detection
- Step 1: Quantity estimation (image) or text dish identification (text/voice)
- Step 1.5: Quantity verification/correction -- image path only
- Step 2.5: Macro calculation
- Step 3: Final categorization

All steps use the exact V1 prompts for output quality parity.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

from calorify.core.llm import get_llm_provider
from calorify.app.nutrition.food_analysis.helpers import calculate_meal_totals
from calorify.app.nutrition.food_analysis.prompts import (
    BRAND_DETECTION_PROMPT,
    STEP_0_DISH_IDENTIFICATION_PROMPT_EXTENDED_EXAMPLES,
    STEP_1_5_QUANTITY_VERIFICATION_PROMPT_V2,
    STEP_1_PALM_REFINED_WITHOUT_ADD_ON_INGREDIENTS_V2_IMPROVING_QUANTITY_EST_V2_WITH_PREIDENTIFIED_CLASSIFICATION_V2,
    STEP_2_5_MACRO_CALCULATION_PROMPT_V2,
    STEP_3_V3,
    SYSTEM_PROMPT,
    TEXT_STEP_1_DISH_IDENTIFICATION_PROMPT,
)
from calorify.app.nutrition.food_analysis.response_models import (
    BrandDetectionResult,
    CorrectedDishList,
    DishForMacroCalculation,
    DishIdentificationResponse,
    LLMMacroNutrients,
    LLMMeal,
    Step2_5Input,
    Step2_5Output,
)

logger = logging.getLogger(__name__)


class FoodAnalysisService:
    """Multi-step food analysis pipeline.

    Two entry points:
    - analyze_text(): for text and voice meal descriptions
    - analyze_image(): for photo-based food logging

    Both converge at _run_macro_pipeline() for Steps 2.5 + 3.
    """

    def __init__(self):
        self.llm = get_llm_provider("openai")

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def analyze_text(
        self,
        meal_description: str,
        metadata: dict[str, Any] | None = None,
    ) -> LLMMeal:
        """Analyze a text meal description. Used for text and voice paths.

        Pipeline: Step 1 (text) -> Step 0.5 (brand) -> Steps 2.5+3 (macro+categorize)
        """
        started = time.time()
        metadata = metadata or {}

        # Step 1: Text dish identification -> CorrectedDishList
        corrected = self._step_1_text_dish_identification(meal_description, metadata)
        if not corrected.is_food:
            logger.info("[FOOD-ANALYSIS] Text input is not food")
            return self._not_food_response()

        # Step 0.5: Brand detection
        brand_result = self._step_0_5_brand_detection(corrected)

        # Steps 2.5 + 3: Shared macro pipeline
        result = self._run_macro_pipeline(corrected, metadata, brand_result)

        elapsed = (time.time() - started) * 1000
        logger.info(
            "[FOOD-ANALYSIS] Text analysis complete: %d dishes, %.0f cal, %.0fms",
            len(result.dishes or []),
            result.total_meal_calories or 0,
            elapsed,
        )
        return result

    def analyze_image(
        self,
        images_base64: list[str],
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> LLMMeal:
        """Analyze food images. Used for image and image+text paths.

        Pipeline: Step 0 (dish ID) -> Step 1 (quantity) -> Step 1.5 (verify)
                  -> Step 0.5 (brand) -> Steps 2.5+3 (macro+categorize)
        """
        started = time.time()
        metadata = metadata or {}

        # Step 0: Dish identification from images
        dish_id = self._step_0_dish_identification(images_base64)
        if not dish_id.is_food:
            logger.info("[FOOD-ANALYSIS] Image input is not food")
            return self._not_food_response()

        # Step 1: Quantity estimation with pre-identified dishes
        dish_list = self._step_1_image_quantity_estimation(
            images_base64, dish_id, description, metadata,
        )

        # Step 1.5: Quantity verification/correction
        corrected = self._step_1_5_quantity_verification(dish_list, metadata)

        # Step 0.5: Brand detection
        brand_result = self._step_0_5_brand_detection(corrected)

        # Steps 2.5 + 3: Shared macro pipeline
        result = self._run_macro_pipeline(corrected, metadata, brand_result)

        elapsed = (time.time() - started) * 1000
        logger.info(
            "[FOOD-ANALYSIS] Image analysis complete: %d dishes, %.0f cal, %.0fms",
            len(result.dishes or []),
            result.total_meal_calories or 0,
            elapsed,
        )
        return result

    # ------------------------------------------------------------------
    # Shared macro pipeline (Steps 2.5 + 3)
    # ------------------------------------------------------------------

    def _run_macro_pipeline(
        self,
        corrected: CorrectedDishList,
        metadata: dict[str, Any],
        brand_result: BrandDetectionResult | None,
    ) -> LLMMeal:
        """Steps 2.5 + 3: Shared across all modalities."""
        # Convert corrected dishes to Step 2.5 input format
        step2_5_input = self._prepare_step_2_5_input(corrected)

        # Step 2.5: Macro calculation
        macro_result = self._step_2_5_macro_calculation(
            step2_5_input, metadata, brand_result,
        )

        # Step 3: Final categorization
        final = self._step_3_categorization(macro_result)

        # Override LLM totals with programmatic calculation
        if final.dishes:
            totals = calculate_meal_totals(final.dishes)
            final.total_meal_calories = totals["total_calories"]
            final.total_macronutrients.protein = totals["total_protein"]
            final.total_macronutrients.carbohydrates = totals["total_carbohydrates"]
            final.total_macronutrients.fats = totals["total_fats"]

        return final

    # ------------------------------------------------------------------
    # Individual pipeline steps
    # ------------------------------------------------------------------

    def _step_0_dish_identification(
        self, images_base64: list[str],
    ) -> DishIdentificationResponse:
        """Step 0: Identify dishes from food images using vision."""
        from calorify.app.nutrition.food_analysis.helpers import crop_image_into_halves

        # Use first image, crop into halves for better identification
        all_images = []
        for img in images_base64[:2]:  # max 2 images for Step 0
            left, right = crop_image_into_halves(img)
            all_images.extend([left, right])

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": STEP_0_DISH_IDENTIFICATION_PROMPT_EXTENDED_EXAMPLES},
        ]

        return self.llm.complete_structured(
            messages=messages,
            response_model=DishIdentificationResponse,
            images=all_images,
        )

    def _step_0_5_brand_detection(
        self, corrected: CorrectedDishList,
    ) -> BrandDetectionResult | None:
        """Step 0.5: Detect branded/packaged food items."""
        if not corrected.dishes:
            return None

        dish_names = [d.dish_name for d in corrected.dishes]
        dish_list_json = json.dumps(
            [{"dish_name": n} for n in dish_names], indent=2,
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"{BRAND_DETECTION_PROMPT}\n\nDishes:\n{dish_list_json}"},
        ]

        try:
            return self.llm.complete_structured(
                messages=messages,
                response_model=BrandDetectionResult,
            )
        except Exception as exc:
            logger.warning("[FOOD-ANALYSIS] Brand detection failed: %s", exc)
            return None

    def _step_1_text_dish_identification(
        self,
        meal_description: str,
        metadata: dict[str, Any],
    ) -> CorrectedDishList:
        """Step 1 (text path): Identify dishes and quantities from text."""
        context_parts = []
        if metadata.get("location"):
            context_parts.append(f"Location: {metadata['location']}")
        if metadata.get("cuisine"):
            context_parts.append(f"Cuisine: {metadata['cuisine']}")
        context = "\n".join(context_parts) if context_parts else "No additional context"

        prompt = TEXT_STEP_1_DISH_IDENTIFICATION_PROMPT.format(
            user_description=meal_description,
            context=context,
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        return self.llm.complete_structured(
            messages=messages,
            response_model=CorrectedDishList,
        )

    def _step_1_image_quantity_estimation(
        self,
        images_base64: list[str],
        dish_id: DishIdentificationResponse,
        description: str | None,
        metadata: dict[str, Any],
    ) -> CorrectedDishList:
        """Step 1 (image path): Estimate quantities with pre-identified dishes."""
        # Build pre-identified dishes JSON for the prompt placeholder
        pre_id_json = json.dumps(
            [{"dish_name": d.dish_name, "confidence": d.confidence}
             for d in dish_id.identified_dishes],
            indent=2,
        )

        # The prompt has an {identified_dishes} placeholder
        prompt = STEP_1_PALM_REFINED_WITHOUT_ADD_ON_INGREDIENTS_V2_IMPROVING_QUANTITY_EST_V2_WITH_PREIDENTIFIED_CLASSIFICATION_V2.format(
            identified_dishes=pre_id_json,
        )

        if description:
            prompt += f"\n\nUser description: {description}"

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        return self.llm.complete_structured(
            messages=messages,
            response_model=CorrectedDishList,
            images=images_base64,
        )

    def _step_1_5_quantity_verification(
        self,
        dish_list: CorrectedDishList,
        metadata: dict[str, Any],
    ) -> CorrectedDishList:
        """Step 1.5: Verify and correct quantity estimates."""
        dishes_json = json.dumps(
            [d.model_dump() for d in dish_list.dishes],
            indent=2,
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"{STEP_1_5_QUANTITY_VERIFICATION_PROMPT_V2}\n\nDishes:\n{dishes_json}"},
        ]

        try:
            return self.llm.complete_structured(
                messages=messages,
                response_model=CorrectedDishList,
            )
        except Exception as exc:
            logger.warning("[FOOD-ANALYSIS] Step 1.5 failed, using uncorrected: %s", exc)
            return dish_list

    def _step_2_5_macro_calculation(
        self,
        step2_5_input: Step2_5Input,
        metadata: dict[str, Any],
        brand_result: BrandDetectionResult | None,
    ) -> Step2_5Output:
        """Step 2.5: Calculate macronutrients for each dish."""
        input_json = json.dumps(step2_5_input.model_dump(), indent=2)

        prompt = f"{STEP_2_5_MACRO_CALCULATION_PROMPT_V2}\n\nInput:\n{input_json}"

        # Add brand info if available
        if brand_result and brand_result.has_branded_items:
            brand_json = json.dumps(brand_result.model_dump(), indent=2)
            prompt += f"\n\nBrand Detection Results:\n{brand_json}"

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        return self.llm.complete_structured(
            messages=messages,
            response_model=Step2_5Output,
        )

    def _step_3_categorization(self, macro_result: Step2_5Output) -> LLMMeal:
        """Step 3: Final categorization with ingredients and preparation."""
        input_json = json.dumps(
            [d.model_dump() for d in macro_result.dishes],
            indent=2,
        )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"{STEP_3_V3}\n\nDishes with macros:\n{input_json}"},
        ]

        return self.llm.complete_structured(
            messages=messages,
            response_model=LLMMeal,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _prepare_step_2_5_input(self, corrected: CorrectedDishList) -> Step2_5Input:
        """Convert CorrectedDishList to Step2_5Input format.

        Converts min/max quantity ranges to single values (uses min, rounded to nearest 5g).
        """
        dishes = []
        for d in corrected.dishes:
            # Use minimum quantity, rounded to nearest 5g
            qty = round(d.quantity_min_grams / 5) * 5 if d.quantity_min_grams else 0
            dishes.append(DishForMacroCalculation(
                dish_name=d.dish_name,
                calorie_per_100_grams=d.calorie_per_100_grams,
                quantity_in_grams=float(qty),
                description=d.description,
                quantity_breakdown=d.quantity_breakdown,
                calorie_breakdown=d.calorie_breakdown,
            ))
        return Step2_5Input(is_food=corrected.is_food, dishes=dishes)

    @staticmethod
    def _not_food_response() -> LLMMeal:
        """Return a not-food LLMMeal response."""
        return LLMMeal(
            is_food=False,
            dishes=[],
            total_meal_calories=0,
            total_macronutrients=LLMMacroNutrients(protein=0, carbohydrates=0, fats=0),
            meal_name=None,
        )
