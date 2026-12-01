"""
Contextual repository — CRUD operations against the ``ContextualEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.contextual.schema import ContextualEvent


class ContextualRepository(BaseRepository[ContextualEvent]):
    """Repository for contextual events."""

    collection_name: str = "ContextualEvent"
    entity_class = ContextualEvent
