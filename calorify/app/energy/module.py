"""
Energy module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.energy.repository import EnergyRepository
from calorify.app.energy.schema import EnergyEvent, EnergyEventLLMResponse, EnergyMemory
from calorify.app.energy.service import EnergyService


class EnergyModule(BaseModule):
    """Concrete module implementation for energy tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.ENERGY

    @property
    def display_name(self) -> str:
        return "Energy"

    @property
    def description(self) -> str:
        return "Energy levels throughout the day, fatigue, and contributing factors. Examples: 'feeling really low energy this afternoon', 'had a great energy day today', 'crashed hard after lunch'"

    @property
    def llm_response_schema(self) -> Type[EnergyEventLLMResponse]:
        return EnergyEventLLMResponse

    @property
    def event_schema(self) -> Type[EnergyEvent]:
        return EnergyEvent

    @property
    def memory_schema(self) -> Type[EnergyMemory]:
        return EnergyMemory

    def create_repository(self, db: Any) -> EnergyRepository:
        return EnergyRepository(db)

    def create_service(self, repo: BaseRepository) -> EnergyService:  # type: ignore[type-arg]
        return EnergyService(repo)
