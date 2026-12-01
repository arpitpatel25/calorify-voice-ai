"""
Hunger & Satiety module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.hunger_satiety.repository import HungerSatietyRepository
from calorify.app.hunger_satiety.schema import (
    HungerSatietyEvent,
    HungerSatietyEventLLMResponse,
    HungerSatietyMemory,
)
from calorify.app.hunger_satiety.service import HungerSatietyService


class HungerSatietyModule(BaseModule):
    """Concrete module implementation for hunger and satiety tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.HUNGER_SATIETY

    @property
    def display_name(self) -> str:
        return "Hunger & Satiety"

    @property
    def description(self) -> str:
        return (
            "Hunger levels, satiety, cravings, and time since last meal. Examples: "
            "'starving right now, haven't eaten since breakfast', 'still feeling full "
            "from lunch', 'craving something sweet'"
        )

    @property
    def llm_response_schema(self) -> Type[HungerSatietyEventLLMResponse]:
        return HungerSatietyEventLLMResponse

    @property
    def event_schema(self) -> Type[HungerSatietyEvent]:
        return HungerSatietyEvent

    @property
    def memory_schema(self) -> Type[HungerSatietyMemory]:
        return HungerSatietyMemory

    def create_repository(self, db: Any) -> HungerSatietyRepository:
        return HungerSatietyRepository(db)

    def create_service(self, repo: BaseRepository) -> HungerSatietyService:  # type: ignore[type-arg]
        return HungerSatietyService(repo)
