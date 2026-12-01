"""
Contextual module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.contextual.repository import ContextualRepository
from calorify.app.contextual.schema import (
    ContextualEvent,
    ContextualEventLLMResponse,
    ContextualMemory,
)
from calorify.app.contextual.service import ContextualService


class ContextualModule(BaseModule):
    """Concrete module implementation for contextual tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.CONTEXTUAL

    @property
    def display_name(self) -> str:
        return "Contextual"

    @property
    def description(self) -> str:
        return (
            "Life context events — travel, work stress, schedule changes, and life "
            "events that affect training and health. Examples: 'traveling to Delhi for "
            "work this week', 'had a really stressful day at work', 'my exams start "
            "next Monday'"
        )

    @property
    def llm_response_schema(self) -> Type[ContextualEventLLMResponse]:
        return ContextualEventLLMResponse

    @property
    def event_schema(self) -> Type[ContextualEvent]:
        return ContextualEvent

    @property
    def memory_schema(self) -> Type[ContextualMemory]:
        return ContextualMemory

    def create_repository(self, db: Any) -> ContextualRepository:
        return ContextualRepository(db)

    def create_service(self, repo: BaseRepository) -> ContextualService:  # type: ignore[type-arg]
        return ContextualService(repo)
