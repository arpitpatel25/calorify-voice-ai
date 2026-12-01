"""
Menstrual Cycle module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.menstrual_cycle.repository import MenstrualCycleRepository
from calorify.app.menstrual_cycle.schema import (
    MenstrualCycleEvent,
    MenstrualCycleEventLLMResponse,
    MenstrualCycleMemory,
)
from calorify.app.menstrual_cycle.service import MenstrualCycleService


class MenstrualCycleModule(BaseModule):
    """Concrete module implementation for menstrual cycle tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.MENSTRUAL_CYCLE

    @property
    def display_name(self) -> str:
        return "Menstrual Cycle"

    @property
    def description(self) -> str:
        return (
            "Period tracking, cycle phase, flow intensity, symptoms, and training "
            "impact. Examples: 'my period started today', 'in my luteal phase, feeling "
            "low energy', 'having bad cramps today'"
        )

    @property
    def llm_response_schema(self) -> Type[MenstrualCycleEventLLMResponse]:
        return MenstrualCycleEventLLMResponse

    @property
    def event_schema(self) -> Type[MenstrualCycleEvent]:
        return MenstrualCycleEvent

    @property
    def memory_schema(self) -> Type[MenstrualCycleMemory]:
        return MenstrualCycleMemory

    def create_repository(self, db: Any) -> MenstrualCycleRepository:
        return MenstrualCycleRepository(db)

    def create_service(self, repo: BaseRepository) -> MenstrualCycleService:  # type: ignore[type-arg]
        return MenstrualCycleService(repo)
