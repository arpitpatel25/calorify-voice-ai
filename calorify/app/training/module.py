"""
Training module — wires schema, repository, and service into a BaseModule.
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.training.repository import TrainingRepository
from calorify.app.training.schema import TrainingEvent, TrainingEventLLMResponse, TrainingMemory
from calorify.app.training.service import TrainingService


class TrainingModule(BaseModule):
    """Concrete module implementation for training tracking."""

    @property
    def name(self) -> ModuleName:
        return ModuleName.TRAINING

    @property
    def display_name(self) -> str:
        return "Training"

    @property
    def description(self) -> str:
        return "Exercises, sets, reps, weights, cardio sessions, duration, RPE, and performance. Examples: 'did bench press 4 sets of 8 at 80kg', 'ran 5km in 25 minutes', 'had a yoga session for 45 minutes'"

    @property
    def llm_response_schema(self) -> Type[TrainingEventLLMResponse]:
        return TrainingEventLLMResponse

    @property
    def event_schema(self) -> Type[TrainingEvent]:
        return TrainingEvent

    @property
    def memory_schema(self) -> Type[TrainingMemory]:
        return TrainingMemory

    def create_repository(self, db: Any) -> TrainingRepository:
        return TrainingRepository(db)

    def create_service(self, repo: BaseRepository) -> TrainingService:  # type: ignore[type-arg]
        return TrainingService(repo)
