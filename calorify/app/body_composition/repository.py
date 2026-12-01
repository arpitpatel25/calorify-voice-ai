"""
Body Composition repository — CRUD operations against the ``BodyCompositionEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.body_composition.schema import BodyCompositionEvent


class BodyCompositionRepository(BaseRepository[BodyCompositionEvent]):
    """Repository for body composition events."""

    collection_name: str = "BodyCompositionEvent"
    entity_class = BodyCompositionEvent
