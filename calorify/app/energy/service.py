"""
Energy service — validation and business logic for energy events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.energy.schema import EnergyEvent

logger = logging.getLogger(__name__)


class EnergyService(BaseService):
    """Service layer for energy events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate energy-specific business rules.

        No custom validation rules beyond base validation.
        """
        errors = super().validate(event)

        if not isinstance(event, EnergyEvent):
            errors.append("Event is not an EnergyEvent")
            return errors

        return errors
