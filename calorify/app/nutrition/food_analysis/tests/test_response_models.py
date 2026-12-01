import pytest

from calorify.app.nutrition.food_analysis.response_models import (
    BrandDetectionResult,
    CorrectedDish,
    CorrectedDishList,
    DishBrandInfo,
    DishIdentificationResponse,
    DishWithMacros,
    IdentifiedDish,
    LLMDish,
    LLMMacroNutrients,
    LLMMeal,
    MacroNutrients,
    Step2_5Output,
)


class TestDishIdentificationResponse:
    def test_valid_multiple_dishes(self):
        data = {
            "is_food": True,
            "identified_dishes": [
                {
                    "dish_name": "Butter Chicken",
                    "confidence": "high",
                    "quadrant_location": "top-left",
                },
                {
                    "dish_name": "Naan",
                    "confidence": "medium",
                    "quadrant_location": "bottom-right",
                },
            ],
        }
        response = DishIdentificationResponse(**data)
        assert response.is_food is True
        assert len(response.identified_dishes) == 2
        assert response.identified_dishes[0].dish_name == "Butter Chicken"
        assert response.identified_dishes[0].confidence == "high"
        assert response.identified_dishes[0].quadrant_location == "top-left"
        assert response.identified_dishes[1].dish_name == "Naan"
        assert response.identified_dishes[1].confidence == "medium"

    def test_not_food(self):
        data = {"is_food": False, "identified_dishes": []}
        response = DishIdentificationResponse(**data)
        assert response.is_food is False
        assert response.identified_dishes == []

    def test_single_dish_multiple_quadrants(self):
        data = {
            "is_food": True,
            "identified_dishes": [
                {
                    "dish_name": "Pizza",
                    "confidence": "high",
                    "quadrant_location": "multiple",
                }
            ],
        }
        response = DishIdentificationResponse(**data)
        assert response.identified_dishes[0].quadrant_location == "multiple"


class TestBrandDetectionResult:
    def test_with_branded_and_non_branded(self):
        data = {
            "dishes": [
                {
                    "dish_name": "Coca-Cola",
                    "is_branded": True,
                    "brand_name": "Coca-Cola",
                },
                {
                    "dish_name": "Plain Rice",
                    "is_branded": False,
                    "brand_name": None,
                },
            ],
            "has_branded_items": True,
        }
        result = BrandDetectionResult(**data)
        assert result.has_branded_items is True
        assert len(result.dishes) == 2
        assert result.dishes[0].is_branded is True
        assert result.dishes[0].brand_name == "Coca-Cola"
        assert result.dishes[1].is_branded is False
        assert result.dishes[1].brand_name is None

    def test_all_non_branded(self):
        data = {
            "dishes": [
                {"dish_name": "Dal", "is_branded": False, "brand_name": None},
                {"dish_name": "Roti", "is_branded": False, "brand_name": None},
            ],
            "has_branded_items": False,
        }
        result = BrandDetectionResult(**data)
        assert result.has_branded_items is False
        assert all(not d.is_branded for d in result.dishes)

    def test_brand_name_defaults_to_none(self):
        dish = DishBrandInfo(dish_name="Samosa", is_branded=False)
        assert dish.brand_name is None


class TestCorrectedDishList:
    def test_with_correction_applied(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "dish_name": "Biryani",
                    "calorie_per_100_grams": 200.0,
                    "quantity_min_grams": 250.0,
                    "quantity_max_grams": 350.0,
                    "description": "Aromatic rice dish with spices and meat",
                    "correction_applied": True,
                    "correction_reason": "Original estimate too low based on serving size",
                    "quantity_breakdown": "Rice: 150g, Meat: 100g, Gravy: 100g",
                    "calorie_breakdown": "Rice: 130 kcal, Meat: 165 kcal",
                }
            ],
        }
        result = CorrectedDishList(**data)
        assert result.is_food is True
        assert len(result.dishes) == 1
        dish = result.dishes[0]
        assert dish.dish_name == "Biryani"
        assert dish.calorie_per_100_grams == 200.0
        assert dish.quantity_min_grams == 250.0
        assert dish.quantity_max_grams == 350.0
        assert dish.correction_applied is True
        assert dish.correction_reason == "Original estimate too low based on serving size"

    def test_without_correction(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "dish_name": "Apple",
                    "calorie_per_100_grams": 52.0,
                    "quantity_min_grams": 150.0,
                    "quantity_max_grams": 200.0,
                    "description": "Fresh red apple",
                    "correction_applied": False,
                }
            ],
        }
        result = CorrectedDishList(**data)
        dish = result.dishes[0]
        assert dish.correction_applied is False
        assert dish.correction_reason is None
        assert dish.quantity_breakdown is None
        assert dish.calorie_breakdown is None

    def test_multiple_dishes(self):
        dishes = [
            {
                "dish_name": f"Dish {i}",
                "calorie_per_100_grams": 100.0 * i,
                "quantity_min_grams": 100.0,
                "quantity_max_grams": 200.0,
                "description": f"Description {i}",
                "correction_applied": False,
            }
            for i in range(1, 4)
        ]
        result = CorrectedDishList(is_food=True, dishes=dishes)
        assert len(result.dishes) == 3
        assert result.dishes[2].dish_name == "Dish 3"


class TestStep2_5Output:
    def test_single_dish_with_macros(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "dish_name": "Grilled Chicken Breast",
                    "calorie_per_100_grams": 165.0,
                    "quantity_in_grams": 200.0,
                    "description": "Lean grilled chicken breast without skin",
                    "dish_macronutrients": {
                        "protein": 62.0,
                        "carbohydrates": 0.0,
                        "fats": 7.2,
                    },
                    "total_calories": 330.0,
                    "macro_calculation_reasoning": "Chicken breast is primarily protein. 200g * 31g/100g = 62g protein",
                }
            ],
        }
        result = Step2_5Output(**data)
        assert result.is_food is True
        assert len(result.dishes) == 1
        dish = result.dishes[0]
        assert dish.dish_name == "Grilled Chicken Breast"
        assert dish.quantity_in_grams == 200.0
        assert dish.total_calories == 330.0
        assert dish.dish_macronutrients.protein == 62.0
        assert dish.dish_macronutrients.carbohydrates == 0.0
        assert dish.dish_macronutrients.fats == 7.2

    def test_multiple_dishes_with_macros(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "dish_name": "Brown Rice",
                    "calorie_per_100_grams": 112.0,
                    "quantity_in_grams": 150.0,
                    "description": "Cooked brown rice",
                    "dish_macronutrients": {
                        "protein": 3.5,
                        "carbohydrates": 23.5,
                        "fats": 0.9,
                    },
                    "total_calories": 168.0,
                    "macro_calculation_reasoning": "Brown rice is mainly carbs",
                },
                {
                    "dish_name": "Lentil Dal",
                    "calorie_per_100_grams": 116.0,
                    "quantity_in_grams": 200.0,
                    "description": "Cooked red lentil soup",
                    "dish_macronutrients": {
                        "protein": 18.0,
                        "carbohydrates": 30.0,
                        "fats": 2.0,
                    },
                    "total_calories": 232.0,
                    "macro_calculation_reasoning": "Lentils are high in protein and carbs",
                },
            ],
        }
        result = Step2_5Output(**data)
        assert len(result.dishes) == 2
        assert result.dishes[0].dish_name == "Brown Rice"
        assert result.dishes[1].dish_macronutrients.protein == 18.0

    def test_macronutrients_model_standalone(self):
        macros = MacroNutrients(protein=25.0, carbohydrates=40.0, fats=10.0)
        assert macros.protein == 25.0
        assert macros.carbohydrates == 40.0
        assert macros.fats == 10.0


class TestLLMMeal:
    def test_full_meal_with_all_fields(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "name": "Masala Dosa",
                    "local_name": "Masale Dose",
                    "brand_name": None,
                    "possible_dishes": ["Plain Dosa", "Rava Dosa"],
                    "major_ingredients": ["whole_grains", "vegetables", "oils"],
                    "calories_per_100g": 133.0,
                    "quantity_in_grams": 250.0,
                    "nos": "1 piece",
                    "total_calories": 332.5,
                    "preparation_method": ["deep_frying", "sauteing"],
                    "problematic_ingredients": ["excess_oil"],
                    "dish_macronutrients": {
                        "protein": 5.0,
                        "carbohydrates": 50.0,
                        "fats": 12.0,
                    },
                }
            ],
            "total_meal_calories": 332.5,
            "total_macronutrients": {
                "protein": 5.0,
                "carbohydrates": 50.0,
                "fats": 12.0,
            },
            "meal_name": "South Indian Breakfast",
        }
        meal = LLMMeal(**data)
        assert meal.is_food is True
        assert meal.meal_name == "South Indian Breakfast"
        assert meal.total_meal_calories == 332.5
        assert len(meal.dishes) == 1

        dish = meal.dishes[0]
        assert dish.name == "Masala Dosa"
        assert dish.local_name == "Masale Dose"
        assert dish.brand_name is None
        assert dish.possible_dishes == ["Plain Dosa", "Rava Dosa"]
        assert "whole_grains" in dish.major_ingredients
        assert "vegetables" in dish.major_ingredients
        assert "oils" in dish.major_ingredients
        assert dish.calories_per_100g == 133.0
        assert dish.quantity_in_grams == 250.0
        assert dish.nos == "1 piece"
        assert dish.total_calories == 332.5
        assert "deep_frying" in dish.preparation_method
        assert "sauteing" in dish.preparation_method
        assert "excess_oil" in dish.problematic_ingredients
        assert dish.dish_macronutrients.protein == 5.0
        assert dish.dish_macronutrients.carbohydrates == 50.0
        assert dish.dish_macronutrients.fats == 12.0

        assert meal.total_macronutrients.protein == 5.0

    def test_meal_with_no_dishes(self):
        data = {
            "is_food": False,
            "dishes": None,
            "total_meal_calories": None,
            "total_macronutrients": {
                "protein": 0.0,
                "carbohydrates": 0.0,
                "fats": 0.0,
            },
            "meal_name": None,
        }
        meal = LLMMeal(**data)
        assert meal.is_food is False
        assert meal.dishes is None
        assert meal.total_meal_calories is None
        assert meal.meal_name is None

    def test_dish_default_factory_fields(self):
        dish = LLMDish(
            name="Plain Rice",
            calories_per_100g=130.0,
            quantity_in_grams=200.0,
            total_calories=260.0,
            dish_macronutrients=LLMMacroNutrients(
                protein=2.5, carbohydrates=28.0, fats=0.3
            ),
        )
        assert dish.possible_dishes == []
        assert dish.major_ingredients == []
        assert dish.preparation_method == []
        assert dish.problematic_ingredients == []
        assert dish.local_name is None
        assert dish.brand_name is None
        assert dish.nos is None

    def test_invalid_major_ingredient_raises(self):
        with pytest.raises(Exception):
            LLMDish(
                name="Dish",
                calories_per_100g=100.0,
                quantity_in_grams=100.0,
                total_calories=100.0,
                major_ingredients=["invalid_ingredient"],
                dish_macronutrients=LLMMacroNutrients(
                    protein=1.0, carbohydrates=1.0, fats=1.0
                ),
            )

    def test_invalid_preparation_method_raises(self):
        with pytest.raises(Exception):
            LLMDish(
                name="Dish",
                calories_per_100g=100.0,
                quantity_in_grams=100.0,
                total_calories=100.0,
                preparation_method=["microwaving"],
                dish_macronutrients=LLMMacroNutrients(
                    protein=1.0, carbohydrates=1.0, fats=1.0
                ),
            )

    def test_invalid_problematic_ingredient_raises(self):
        with pytest.raises(Exception):
            LLMDish(
                name="Dish",
                calories_per_100g=100.0,
                quantity_in_grams=100.0,
                total_calories=100.0,
                problematic_ingredients=["bad_stuff"],
                dish_macronutrients=LLMMacroNutrients(
                    protein=1.0, carbohydrates=1.0, fats=1.0
                ),
            )

    def test_branded_dish(self):
        data = {
            "is_food": True,
            "dishes": [
                {
                    "name": "Lay's Classic Chips",
                    "brand_name": "Lay's",
                    "calories_per_100g": 536.0,
                    "quantity_in_grams": 28.0,
                    "total_calories": 150.0,
                    "problematic_ingredients": ["excess_oil", "artificial_flavors"],
                    "preparation_method": ["deep_frying"],
                    "dish_macronutrients": {
                        "protein": 2.0,
                        "carbohydrates": 15.0,
                        "fats": 9.0,
                    },
                }
            ],
            "total_meal_calories": 150.0,
            "total_macronutrients": {
                "protein": 2.0,
                "carbohydrates": 15.0,
                "fats": 9.0,
            },
        }
        meal = LLMMeal(**data)
        assert meal.dishes[0].brand_name == "Lay's"
        assert "artificial_flavors" in meal.dishes[0].problematic_ingredients
