"""
Illness module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Optional, Type

from calorify.core.base_memory import BaseModuleMemory
from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.illness.repository import IllnessRepository
from calorify.app.illness.schema import IllnessEvent, IllnessEventLLMResponse
from calorify.app.illness.service import IllnessService


class IllnessModule(BaseModule):
    """Concrete module implementation for illness tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.ILLNESS

    @property
    def display_name(self) -> str:
        return "Illness"

    @property
    def description(self) -> str:
        return (
            "Sickness, symptoms, severity, temperature, medication, and impact on "
            "training and work. Examples: 'coming down with a cold, sore throat and "
            "runny nose', 'had a fever of 101 last night', 'feeling better today, "
            "symptoms mostly gone'"
        )

    @property
    def llm_response_schema(self) -> Type[IllnessEventLLMResponse]:
        return IllnessEventLLMResponse

    @property
    def event_schema(self) -> Type[IllnessEvent]:
        return IllnessEvent

    @property
    def memory_schema(self) -> Optional[Type[BaseModuleMemory]]:
        return None

    def create_repository(self, db: Any) -> IllnessRepository:
        return IllnessRepository(db)

    def create_service(self, repo: BaseRepository) -> IllnessService:  # type: ignore[type-arg]
        return IllnessService(repo)
