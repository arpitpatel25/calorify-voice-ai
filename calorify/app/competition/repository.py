"""
Competition repository — CRUD operations against the ``CompetitionEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.competition.schema import CompetitionEvent


class CompetitionRepository(BaseRepository[CompetitionEvent]):
    """Repository for competition events."""

    collection_name: str = "CompetitionEvent"
    entity_class = CompetitionEvent
