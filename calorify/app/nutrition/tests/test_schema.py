"""Tests for enriched NutritionEvent schema — Task 1 of nutrition pipeline migration."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from calorify.app.nutrition.schema import FoodItem, NutritionEvent, ProcessingStatus


def _base_event_kwargs() -> dict:
    return {
        "user_id": "user_123",
        "event_date": datetime(2026, 3, 27, 12, 0, 0, tzinfo=timezone.utc),
    }


class TestFoodItemNewFields:
    """FoodItem with all new fields serializes correctly."""

    def test_full_food_item_serializes(self):
        item = FoodItem(
            food_name="Chicken Tikka Masala",
            local_name="Murgh Tikka Masala",
            brand_name="Haldirams",
            possible_dishes=["chicken curry", "tikka masala"],
            major_ingredients=["chicken", "tomato", "cream", "spices"],
            calories_per_100g=150.0,
            quantity_in_grams=250.0,
            quantity="1 bowl",
            calories=375.0,
            protein_g=30.0,
            carbs_g=15.0,
            fat_g=18.0,
            fiber_g=2.0,
            preparation_method=["grilled", "simmered"],
            problematic_ingredients=["cream", "butter"],
            notes="High fat due to cream",
        )
        data = item.model_dump()

        assert data["food_name"] == "Chicken Tikka Masala"
        assert data["local_name"] == "Murgh Tikka Masala"
        assert data["brand_name"] == "Haldirams"
        assert data["possible_dishes"] == ["chicken curry", "tikka masala"]
        assert data["major_ingredients"] == ["chicken", "tomato", "cream", "spices"]
        assert data["calories_per_100g"] == 150.0
        assert data["quantity_in_grams"] == 250.0
        assert data["quantity"] == "1 bowl"
        assert data["calories"] == 375.0
        assert data["protein_g"] == 30.0
        assert data["carbs_g"] == 15.0
        assert data["fat_g"] == 18.0
        assert data["fiber_g"] == 2.0
        assert data["preparation_method"] == ["grilled", "simmered"]
        assert data["problematic_ingredients"] == ["cream", "butter"]
        assert data["notes"] == "High fat due to cream"

    def test_food_item_list_fields_default_to_empty(self):
        item = FoodItem(food_name="Apple")
        assert item.possible_dishes == []
        assert item.major_ingredients == []
        assert item.preparation_method == []
        assert item.problematic_ingredients == []

    def test_food_item_optional_fields_default_to_none(self):
        item = FoodItem(food_name="Apple")
        assert item.local_name is None
        assert item.brand_name is None
        assert item.calories_per_100g is None
        assert item.quantity_in_grams is None
        assert item.quantity is None
        assert item.calories is None
        assert item.notes is None


class TestNutritionEventProcessingStatus:
    """NutritionEvent with ProcessingStatus.PROCESSING serializes correctly."""

    def test_processing_event_to_mongo_produces_string(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            processing_status=ProcessingStatus.PROCESSING,
            images=["s3://bucket/image1.jpg", "s3://bucket/image2.jpg"],
        )
        data = event.to_mongo()

        assert data["processing_status"] == "processing"
        assert data["images"] == ["s3://bucket/image1.jpg", "s3://bucket/image2.jpg"]

    def test_processing_event_allows_empty_foods(self):
        """PROCESSING events with no foods should not trigger validation errors in service."""
        event = NutritionEvent(
            **_base_event_kwargs(),
            processing_status=ProcessingStatus.PROCESSING,
            images=["s3://bucket/image.jpg"],
        )
        assert event.foods == []
        assert event.processing_status == ProcessingStatus.PROCESSING

    def test_failed_event_to_mongo(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            processing_status=ProcessingStatus.FAILED,
            error_message="OpenAI API timeout",
        )
        data = event.to_mongo()
        assert data["processing_status"] == "failed"
        assert data["error_message"] == "OpenAI API timeout"

    def test_analysis_metadata_fields(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            processing_status=ProcessingStatus.PROCESSING,
            is_food=True,
            meal_name="Lunch",
            user_instructions="Count macros carefully",
            raw_analysis={"confidence": 0.95, "model": "gpt-4o"},
        )
        assert event.is_food is True
        assert event.meal_name == "Lunch"
        assert event.user_instructions == "Count macros carefully"
        assert event.raw_analysis == {"confidence": 0.95, "model": "gpt-4o"}


class TestNutritionEventBackwardCompatibility:
    """Backward compatibility: existing events default to COMPLETED."""

    def test_default_processing_status_is_completed(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            foods=[FoodItem(food_name="Banana", calories=90.0)],
        )
        assert event.processing_status == ProcessingStatus.COMPLETED

    def test_completed_event_to_mongo_produces_completed_string(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            foods=[FoodItem(food_name="Banana", calories=90.0)],
        )
        data = event.to_mongo()
        assert data["processing_status"] == "completed"

    def test_images_default_to_empty_list(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            foods=[FoodItem(food_name="Banana", calories=90.0)],
        )
        assert event.images == []

    def test_new_optional_fields_default_to_none(self):
        event = NutritionEvent(
            **_base_event_kwargs(),
            foods=[FoodItem(food_name="Banana", calories=90.0)],
        )
        assert event.processing_started_at is None
        assert event.processing_completed_at is None
        assert event.error_message is None
        assert event.is_food is None
        assert event.meal_name is None
        assert event.user_instructions is None
        assert event.raw_analysis is None
