"""
Sleep module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.sleep.repository import SleepRepository
from calorify.app.sleep.schema import SleepEvent, SleepEventLLMResponse, SleepMemory
from calorify.app.sleep.service import SleepService


class SleepModule(BaseModule):
    """Concrete module implementation for sleep tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.SLEEP

    @property
    def display_name(self) -> str:
        return "Sleep"

    @property
    def description(self) -> str:
        return "Sleep duration, quality, bedtime, wake time, disruptions, naps, and restfulness. Examples: 'slept about 6 hours last night', 'woke up at 3am and couldn't fall back asleep', 'took a 20 minute nap after lunch'"

    @property
    def llm_response_schema(self) -> Type[SleepEventLLMResponse]:
        return SleepEventLLMResponse

    @property
    def event_schema(self) -> Type[SleepEvent]:
        return SleepEvent

    @property
    def memory_schema(self) -> Type[SleepMemory]:
        return SleepMemory

    def create_repository(self, db: Any) -> SleepRepository:
        return SleepRepository(db)

    def create_service(self, repo: BaseRepository) -> SleepService:  # type: ignore[type-arg]
        return SleepService(repo)
