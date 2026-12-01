"""
Supplements repository — CRUD operations against the ``SupplementEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.supplements.schema import SupplementEvent


class SupplementsRepository(BaseRepository[SupplementEvent]):
    """Repository for supplement events."""

    collection_name: str = "SupplementEvent"
    entity_class = SupplementEvent
