"""
Alcohol repository — CRUD operations against the ``AlcoholEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.alcohol.schema import AlcoholEvent


class AlcoholRepository(BaseRepository[AlcoholEvent]):
    """Repository for alcohol events."""

    collection_name: str = "AlcoholEvent"
    entity_class = AlcoholEvent
