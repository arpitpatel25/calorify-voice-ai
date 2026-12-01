"""
Hunger & Satiety repository — CRUD operations against the ``HungerSatietyEvent`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.hunger_satiety.schema import HungerSatietyEvent


class HungerSatietyRepository(BaseRepository[HungerSatietyEvent]):
    """Repository for hunger and satiety events."""

    collection_name: str = "HungerSatietyEvent"
    entity_class = HungerSatietyEvent
