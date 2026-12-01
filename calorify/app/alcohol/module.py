"""
Alcohol module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.alcohol.repository import AlcoholRepository
from calorify.app.alcohol.schema import AlcoholEvent, AlcoholEventLLMResponse, AlcoholMemory
from calorify.app.alcohol.service import AlcoholService


class AlcoholModule(BaseModule):
    """Concrete module implementation for alcohol tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.ALCOHOL

    @property
    def display_name(self) -> str:
        return "Alcohol"

    @property
    def description(self) -> str:
        return "Alcoholic drinks, quantities, context, and next-day effects. Examples: 'had 3 beers at dinner', 'went out drinking last night, had about 5 drinks', 'had a glass of wine with dinner'"

    @property
    def llm_response_schema(self) -> Type[AlcoholEventLLMResponse]:
        return AlcoholEventLLMResponse

    @property
    def event_schema(self) -> Type[AlcoholEvent]:
        return AlcoholEvent

    @property
    def memory_schema(self) -> Type[AlcoholMemory]:
        return AlcoholMemory

    def create_repository(self, db: Any) -> AlcoholRepository:
        return AlcoholRepository(db)

    def create_service(self, repo: BaseRepository) -> AlcoholService:  # type: ignore[type-arg]
        return AlcoholService(repo)
