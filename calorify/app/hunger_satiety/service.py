"""
Hunger & Satiety service — validation and business logic for hunger/satiety events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.hunger_satiety.schema import HungerSatietyEvent

logger = logging.getLogger(__name__)


class HungerSatietyService(BaseService):
    """Service layer for hunger/satiety events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate hunger-satiety-specific business rules.

        No custom validation rules beyond base validation.
        """
        errors = super().validate(event)

        if not isinstance(event, HungerSatietyEvent):
            errors.append("Event is not a HungerSatietyEvent")
            return errors

        return errors
