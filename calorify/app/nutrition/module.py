"""
Nutrition module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from pymongo.database import Database

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.nutrition.repository import NutritionRepository
from calorify.app.nutrition.schema import NutritionEvent, NutritionEventLLMResponse, NutritionMemory
from calorify.app.nutrition.service import NutritionService


class NutritionModule(BaseModule):
    """Concrete module implementation for nutrition tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.NUTRITION

    @property
    def display_name(self) -> str:
        return "Nutrition"

    @property
    def description(self) -> str:
        return "Meals, food intake, calories, macros, snacks, drinks, and eating context. Examples: 'I had eggs and toast for breakfast', 'grabbed a protein shake after the workout', 'had pizza for dinner, about 1200 calories'"

    @property
    def llm_response_schema(self) -> Type[NutritionEventLLMResponse]:
        return NutritionEventLLMResponse

    @property
    def event_schema(self) -> Type[NutritionEvent]:
        return NutritionEvent

    @property
    def memory_schema(self) -> Type[NutritionMemory]:
        return NutritionMemory

    def create_repository(self, db: Any) -> NutritionRepository:
        return NutritionRepository(db)

    def create_service(self, repo: BaseRepository) -> NutritionService:  # type: ignore[type-arg]
        return NutritionService(repo)
