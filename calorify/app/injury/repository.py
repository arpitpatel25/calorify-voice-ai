"""
Injury repository — CRUD operations against the ``InjuryEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.injury.schema import InjuryEvent


class InjuryRepository(BaseRepository[InjuryEvent]):
    """Repository for injury events."""

    collection_name: str = "InjuryEvent"
    entity_class = InjuryEvent
