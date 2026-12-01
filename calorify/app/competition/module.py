"""
Competition module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.competition.repository import CompetitionRepository
from calorify.app.competition.schema import (
    CompetitionEvent,
    CompetitionEventLLMResponse,
    CompetitionMemory,
)
from calorify.app.competition.service import CompetitionService


class CompetitionModule(BaseModule):
    """Concrete module implementation for competition tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.COMPETITION

    @property
    def display_name(self) -> str:
        return "Competition"

    @property
    def description(self) -> str:
        return (
            "Competitions, races, matches, tournaments, results, and performance. "
            "Examples: 'ran a 5K race today, finished in 22 minutes', 'had a "
            "powerlifting meet, hit a 180kg squat', 'we won our basketball game 78-65'"
        )

    @property
    def llm_response_schema(self) -> Type[CompetitionEventLLMResponse]:
        return CompetitionEventLLMResponse

    @property
    def event_schema(self) -> Type[CompetitionEvent]:
        return CompetitionEvent

    @property
    def memory_schema(self) -> Type[CompetitionMemory]:
        return CompetitionMemory

    def create_repository(self, db: Any) -> CompetitionRepository:
        return CompetitionRepository(db)

    def create_service(self, repo: BaseRepository) -> CompetitionService:  # type: ignore[type-arg]
        return CompetitionService(repo)
