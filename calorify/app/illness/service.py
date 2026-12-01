"""
Illness service — validation and business logic for illness events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.illness.schema import IllnessEvent

logger = logging.getLogger(__name__)


class IllnessService(BaseService):
    """Service layer for illness events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate illness-specific business rules.

        Rules:
        - temperature_celsius must be between 30 and 45 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, IllnessEvent):
            errors.append("Event is not an IllnessEvent")
            return errors

        if event.temperature_celsius is not None and not 30 <= event.temperature_celsius <= 45:
            errors.append(
                f"temperature_celsius must be between 30 and 45, got {event.temperature_celsius}"
            )

        return errors
