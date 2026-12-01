"""
Energy repository — CRUD operations against the ``energy_events`` collection.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.energy.schema import EnergyEvent


class EnergyRepository(BaseRepository[EnergyEvent]):
    """Repository for energy events."""

    collection_name: str = "EnergyEvent"
    entity_class = EnergyEvent
