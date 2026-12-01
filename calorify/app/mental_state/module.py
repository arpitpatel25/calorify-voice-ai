"""
Mental State module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.mental_state.repository import MentalStateRepository
from calorify.app.mental_state.schema import MentalStateEvent, MentalStateEventLLMResponse, MentalStateMemory
from calorify.app.mental_state.service import MentalStateService


class MentalStateModule(BaseModule):
    """Concrete module implementation for mental state tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.MENTAL_STATE

    @property
    def display_name(self) -> str:
        return "Mental State"

    @property
    def description(self) -> str:
        return "Mood, stress, anxiety, focus, motivation, confidence, and coping actions. Examples: 'feeling really stressed about work today', 'mood has been great all week', 'had a lot of anxiety before the competition'"

    @property
    def llm_response_schema(self) -> Type[MentalStateEventLLMResponse]:
        return MentalStateEventLLMResponse

    @property
    def event_schema(self) -> Type[MentalStateEvent]:
        return MentalStateEvent

    @property
    def memory_schema(self) -> Type[MentalStateMemory]:
        return MentalStateMemory

    def create_repository(self, db: Any) -> MentalStateRepository:
        return MentalStateRepository(db)

    def create_service(self, repo: BaseRepository) -> MentalStateService:  # type: ignore[type-arg]
        return MentalStateService(repo)
