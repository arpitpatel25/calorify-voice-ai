"""
Training repository — CRUD operations against the ``TrainingEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.training.schema import TrainingEvent


class TrainingRepository(BaseRepository[TrainingEvent]):
    """Repository for training events."""

    collection_name: str = "TrainingEvent"
    entity_class = TrainingEvent
