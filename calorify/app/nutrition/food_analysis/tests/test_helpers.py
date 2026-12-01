"""Tests for food analysis helpers."""

import pytest
from calorify.app.nutrition.food_analysis.helpers import (
    calculate_meal_totals,
    convert_llm_meal_to_event_data,
)


class MockMacros:
    def __init__(self, protein=0, carbohydrates=0, fats=0):
        self.protein = protein
        self.carbohydrates = carbohydrates
        self.fats = fats


class MockDish:
    def __init__(self, calorie_per_100_grams=0, quantity_in_grams=0, protein=0, carbs=0, fats=0):
        self.calorie_per_100_grams = calorie_per_100_grams
        self.calories_per_100g = calorie_per_100_grams  # alias
        self.quantity_in_grams = quantity_in_grams
        self.dish_macronutrients = MockMacros(protein, carbs, fats)


class TestCalculateMealTotals:
    def test_single_dish(self):
        dishes = [MockDish(calorie_per_100_grams=200, quantity_in_grams=150, protein=10, carbs=20, fats=5)]
        result = calculate_meal_totals(dishes)
        assert result["total_calories"] == 300.0
        assert result["total_protein"] == 10.0
        assert result["total_carbohydrates"] == 20.0
        assert result["total_fats"] == 5.0

    def test_multi_dish(self):
        dishes = [
            MockDish(calorie_per_100_grams=196, quantity_in_grams=120, protein=13, carbs=1.6, fats=15),
            MockDish(calorie_per_100_grams=265, quantity_in_grams=30, protein=2.7, carbs=14, fats=1.2),
        ]
        result = calculate_meal_totals(dishes)
        assert 310 < result["total_calories"] < 320
        assert result["total_protein"] == 15.7

    def test_empty_dishes(self):
        result = calculate_meal_totals([])
        assert result["total_calories"] == 0.0

    def test_zero_quantity(self):
        dishes = [MockDish(calorie_per_100_grams=200, quantity_in_grams=0)]
        result = calculate_meal_totals(dishes)
        assert result["total_calories"] == 0.0

    def test_dict_input(self):
        dishes = [{"calorie_per_100_grams": 200, "quantity_in_grams": 100, "dish_macronutrients": {"protein": 10, "carbohydrates": 20, "fats": 5}}]
        result = calculate_meal_totals(dishes)
        assert result["total_calories"] == 200.0
        assert result["total_protein"] == 10.0


class TestConvertLLMMealToEventData:
    def test_basic_conversion(self):
        from calorify.app.nutrition.food_analysis.response_models import LLMMeal, LLMDish, LLMMacroNutrients

        meal = LLMMeal(
            is_food=True,
            dishes=[LLMDish(
                name="Scrambled Eggs",
                calories_per_100g=196.0,
                quantity_in_grams=120.0,
                total_calories=235.0,
                nos="2 eggs",
                major_ingredients=["eggs", "oils"],
                preparation_method=["sauteing"],
                problematic_ingredients=["excess_oil"],
                dish_macronutrients=LLMMacroNutrients(protein=13.0, carbohydrates=1.6, fats=15.0),
            )],
            total_meal_calories=235.0,
            total_macronutrients=LLMMacroNutrients(protein=13.0, carbohydrates=1.6, fats=15.0),
            meal_name="Scrambled Eggs",
        )

        foods, totals = convert_llm_meal_to_event_data(meal)
        assert len(foods) == 1
        assert foods[0].food_name == "Scrambled Eggs"
        assert foods[0].calories_per_100g == 196.0
        assert foods[0].protein_g == 13.0
        assert foods[0].quantity == "2 eggs"
        assert "eggs" in foods[0].major_ingredients
        assert "sauteing" in foods[0].preparation_method
        assert totals["total_protein"] == 13.0

    def test_empty_dishes(self):
        from calorify.app.nutrition.food_analysis.response_models import LLMMeal, LLMMacroNutrients

        meal = LLMMeal(
            is_food=False,
            dishes=[],
            total_meal_calories=0,
            total_macronutrients=LLMMacroNutrients(protein=0, carbohydrates=0, fats=0),
        )
        foods, totals = convert_llm_meal_to_event_data(meal)
        assert len(foods) == 0
        assert totals["total_calories"] == 0.0
