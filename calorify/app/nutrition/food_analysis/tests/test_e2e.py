"""
End-to-end integration tests for the food analysis pipeline.

These tests make REAL LLM API calls and require OPENAI_API_KEY.
Run with: pytest calorify/app/nutrition/food_analysis/tests/test_e2e.py -v -m integration

Uses generous assertion ranges since LLM outputs are non-deterministic.
"""

import pytest

from calorify.app.nutrition.food_analysis.service import FoodAnalysisService
from calorify.app.nutrition.food_analysis.helpers import convert_llm_meal_to_event_data


@pytest.mark.integration
class TestTextAnalysisE2E:
    """Test text-based food analysis end-to-end."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = FoodAnalysisService()

    def test_simple_meal(self):
        """Simple meal: eggs and toast."""
        result = self.service.analyze_text("2 scrambled eggs and 1 slice of toast")

        assert result.is_food is True
        assert len(result.dishes) >= 2
        assert result.total_meal_calories is not None
        assert result.total_meal_calories > 150  # at minimum
        assert result.total_macronutrients.protein > 8  # eggs have good protein

    def test_full_meal_with_details(self):
        """Full meal: chicken, rice, broccoli — verify V1-quality detail."""
        result = self.service.analyze_text(
            "Grilled chicken breast with brown rice and steamed broccoli"
        )

        assert result.is_food is True
        assert len(result.dishes) >= 2  # at least chicken + one side
        assert result.total_meal_calories > 300
        assert result.total_macronutrients.protein > 25  # chicken is high protein

        # Verify per-dish detail exists (V1-quality check)
        for dish in result.dishes:
            assert dish.calories_per_100g > 0
            assert dish.quantity_in_grams > 0
            assert dish.dish_macronutrients is not None
            assert dish.dish_macronutrients.protein >= 0

    def test_voice_style_casual(self):
        """Casual voice description: protein shake and almonds."""
        result = self.service.analyze_text(
            "had a protein shake with banana after gym, and some almonds"
        )

        assert result.is_food is True
        assert result.total_meal_calories > 200
        assert result.total_macronutrients.protein > 5  # protein shake (varies by LLM estimation)

    def test_conversion_to_food_items(self):
        """Verify LLMMeal → FoodItem conversion produces valid V2 events."""
        result = self.service.analyze_text("Grilled salmon with mashed potatoes")

        foods, totals = convert_llm_meal_to_event_data(result)

        assert len(foods) >= 2
        assert totals["total_calories"] > 200
        assert totals["total_protein"] > 15

        # Check FoodItem fields are populated
        for food in foods:
            assert food.food_name  # not empty
            assert food.calories_per_100g is not None
            assert food.quantity_in_grams is not None
            assert food.calories is not None

    def test_not_food(self):
        """Non-food input should return is_food=False."""
        result = self.service.analyze_text(
            "I went for a 5km run in the park this morning"
        )

        assert result.is_food is False


@pytest.mark.integration
class TestTextAnalysisIngredients:
    """Test that major_ingredients and preparation_method are populated."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = FoodAnalysisService()

    def test_ingredients_and_preparation(self):
        """Deep-fried chicken should have preparation method and ingredients."""
        result = self.service.analyze_text("Deep fried chicken wings with fries")

        assert result.is_food is True
        assert len(result.dishes) >= 1

        # At least one dish should have these populated
        has_prep = any(len(d.preparation_method) > 0 for d in result.dishes)
        has_ingredients = any(len(d.major_ingredients) > 0 for d in result.dishes)

        assert has_prep, "No dish has preparation_method"
        assert has_ingredients, "No dish has major_ingredients"
