"""
Injury module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Optional, Type

from calorify.core.base_memory import BaseModuleMemory
from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.injury.repository import InjuryRepository
from calorify.app.injury.schema import InjuryEvent, InjuryEventLLMResponse
from calorify.app.injury.service import InjuryService


class InjuryModule(BaseModule):
    """Concrete module implementation for injury tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.INJURY

    @property
    def display_name(self) -> str:
        return "Injury"

    @property
    def description(self) -> str:
        return (
            "Injuries, pain, body part affected, severity, diagnosis, treatment, and "
            "impact on training. Examples: 'my shoulder has been hurting since "
            "yesterday', 'tweaked my lower back during deadlifts', 'knee pain is "
            "getting better, down to a 3 out of 10'"
        )

    @property
    def llm_response_schema(self) -> Type[InjuryEventLLMResponse]:
        return InjuryEventLLMResponse

    @property
    def event_schema(self) -> Type[InjuryEvent]:
        return InjuryEvent

    @property
    def memory_schema(self) -> Optional[Type[BaseModuleMemory]]:
        return None

    def create_repository(self, db: Any) -> InjuryRepository:
        return InjuryRepository(db)

    def create_service(self, repo: BaseRepository) -> InjuryService:  # type: ignore[type-arg]
        return InjuryService(repo)
