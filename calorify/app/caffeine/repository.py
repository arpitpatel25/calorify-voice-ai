"""
Caffeine repository — CRUD operations against the ``CaffeineEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.caffeine.schema import CaffeineEvent


class CaffeineRepository(BaseRepository[CaffeineEvent]):
    """Repository for caffeine events."""

    collection_name: str = "CaffeineEvent"
    entity_class = CaffeineEvent
