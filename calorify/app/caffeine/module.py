"""
Caffeine module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.caffeine.repository import CaffeineRepository
from calorify.app.caffeine.schema import CaffeineEvent, CaffeineEventLLMResponse, CaffeineMemory
from calorify.app.caffeine.service import CaffeineService


class CaffeineModule(BaseModule):
    """Concrete module implementation for caffeine tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.CAFFEINE

    @property
    def display_name(self) -> str:
        return "Caffeine"

    @property
    def description(self) -> str:
        return "Coffee, tea, energy drinks, pre-workout supplements, and caffeine timing. Examples: 'had a double espresso at 4pm', 'drank a Red Bull before the gym', 'had my morning coffee around 7'"

    @property
    def llm_response_schema(self) -> Type[CaffeineEventLLMResponse]:
        return CaffeineEventLLMResponse

    @property
    def event_schema(self) -> Type[CaffeineEvent]:
        return CaffeineEvent

    @property
    def memory_schema(self) -> Type[CaffeineMemory]:
        return CaffeineMemory

    def create_repository(self, db: Any) -> CaffeineRepository:
        return CaffeineRepository(db)

    def create_service(self, repo: BaseRepository) -> CaffeineService:  # type: ignore[type-arg]
        return CaffeineService(repo)
