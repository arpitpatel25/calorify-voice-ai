"""
Body Composition module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.body_composition.repository import BodyCompositionRepository
from calorify.app.body_composition.schema import (
    BodyCompositionEvent,
    BodyCompositionEventLLMResponse,
    BodyCompositionMemory,
)
from calorify.app.body_composition.service import BodyCompositionService


class BodyCompositionModule(BaseModule):
    """Concrete module implementation for body composition tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.BODY_COMPOSITION

    @property
    def display_name(self) -> str:
        return "Body Composition"

    @property
    def description(self) -> str:
        return (
            "Body weight, body fat percentage, measurements (waist, chest, arms, "
            "etc.), and body image. Examples: 'weighed in at 82kg this morning', "
            "'body fat is around 15%', 'my arms are measuring 16 inches now'"
        )

    @property
    def llm_response_schema(self) -> Type[BodyCompositionEventLLMResponse]:
        return BodyCompositionEventLLMResponse

    @property
    def event_schema(self) -> Type[BodyCompositionEvent]:
        return BodyCompositionEvent

    @property
    def memory_schema(self) -> Type[BodyCompositionMemory]:
        return BodyCompositionMemory

    def create_repository(self, db: Any) -> BodyCompositionRepository:
        return BodyCompositionRepository(db)

    def create_service(self, repo: BaseRepository) -> BodyCompositionService:  # type: ignore[type-arg]
        return BodyCompositionService(repo)
