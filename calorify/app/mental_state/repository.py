"""
Mental State repository — CRUD operations against the ``mental_state_events`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.mental_state.schema import MentalStateEvent


class MentalStateRepository(BaseRepository[MentalStateEvent]):
    """Repository for mental state events."""

    collection_name: str = "MentalStateEvent"
    entity_class = MentalStateEvent
