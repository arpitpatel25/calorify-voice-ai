"""
Menstrual Cycle service — validation and business logic for menstrual cycle events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.menstrual_cycle.schema import MenstrualCycleEvent

logger = logging.getLogger(__name__)


class MenstrualCycleService(BaseService):
    """Service layer for menstrual cycle events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate menstrual-cycle-specific business rules.

        The `MenstrualCycleEvent` schema currently carries:
        ``event_type``, ``cycle_id``, ``cycle_phase``, ``flow_intensity``,
        ``symptoms``, ``energy_level``, ``mood``, ``training_impact``, and
        the usual BaseEvent fields. There is no ``cycle_day`` column, so
        we don't (and can't) validate one here. An earlier version of
        this validator referenced ``event.cycle_day`` and raised
        AttributeError on every POST — see req_id=1f7e8d76 in the
        calorifyAi-v2-api-dev logs (2026-04-11).
        """
        errors = super().validate(event)

        if not isinstance(event, MenstrualCycleEvent):
            errors.append("Event is not a MenstrualCycleEvent")
            return errors

        # No module-specific field-level validation beyond BaseService
        # right now. Add checks here if/when new required constraints
        # are introduced on the schema.
        return errors
