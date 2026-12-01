"""
Menstrual Cycle repository — CRUD operations against the ``menstrual_cycle_events`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.menstrual_cycle.schema import MenstrualCycleEvent


class MenstrualCycleRepository(BaseRepository[MenstrualCycleEvent]):
    """Repository for menstrual cycle events."""

    collection_name: str = "MenstrualCycleEvent"
    entity_class = MenstrualCycleEvent
