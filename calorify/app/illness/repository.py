"""
Illness repository — CRUD operations against the ``illness_events`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.illness.schema import IllnessEvent


class IllnessRepository(BaseRepository[IllnessEvent]):
    """Repository for illness events."""

    collection_name: str = "IllnessEvent"
    entity_class = IllnessEvent
