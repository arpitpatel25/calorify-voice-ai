"""
Alcohol service — validation and business logic for alcohol events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.alcohol.schema import AlcoholEvent

logger = logging.getLogger(__name__)


class AlcoholService(BaseService):
    """Service layer for alcohol events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate alcohol-specific business rules.

        Rules:
        - total_standard_drinks must be >= 0 when provided.
        - duration_hours must be >= 0 when provided.
        - Each drink must have quantity >= 1.
        """
        errors = super().validate(event)

        if not isinstance(event, AlcoholEvent):
            errors.append("Event is not an AlcoholEvent")
            return errors

        if event.total_standard_drinks is not None and event.total_standard_drinks < 0:
            errors.append(f"total_standard_drinks must be >= 0, got {event.total_standard_drinks}")

        if event.duration_hours is not None and event.duration_hours < 0:
            errors.append(f"duration_hours must be >= 0, got {event.duration_hours}")

        for i, drink in enumerate(event.drinks):
            if drink.quantity < 1:
                errors.append(f"drinks[{i}].quantity must be >= 1, got {drink.quantity}")

        return errors
