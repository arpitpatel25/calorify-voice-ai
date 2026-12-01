"""
Supplements module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.supplements.repository import SupplementsRepository
from calorify.app.supplements.schema import SupplementEvent, SupplementEventLLMResponse, SupplementsMemory
from calorify.app.supplements.service import SupplementsService


class SupplementsModule(BaseModule):
    """Concrete module implementation for supplement tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.SUPPLEMENTS

    @property
    def display_name(self) -> str:
        return "Supplements"

    @property
    def description(self) -> str:
        return "Vitamins, minerals, protein powder, creatine, and supplement adherence. Examples: 'took my creatine and vitamin D this morning', 'had a protein shake with 30g whey', 'forgot to take my fish oil today'"

    @property
    def llm_response_schema(self) -> Type[SupplementEventLLMResponse]:
        return SupplementEventLLMResponse

    @property
    def event_schema(self) -> Type[SupplementEvent]:
        return SupplementEvent

    @property
    def memory_schema(self) -> Type[SupplementsMemory]:
        return SupplementsMemory

    def create_repository(self, db: Any) -> SupplementsRepository:
        return SupplementsRepository(db)

    def create_service(self, repo: BaseRepository) -> SupplementsService:  # type: ignore[type-arg]
        return SupplementsService(repo)
