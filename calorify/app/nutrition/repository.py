"""
Nutrition repository — CRUD operations against the ``CalorieEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.nutrition.schema import NutritionEvent


class NutritionRepository(BaseRepository[NutritionEvent]):
    """Repository for nutrition events."""

    collection_name: str = "CalorieEvent"
    entity_class = NutritionEvent
