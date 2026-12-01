"""
Caffeine service — validation and business logic for caffeine events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.caffeine.schema import CaffeineEvent

logger = logging.getLogger(__name__)


class CaffeineService(BaseService):
    """Service layer for caffeine events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate caffeine-specific business rules.

        Rules:
        - caffeine_mg must be >= 0 when provided.
        - energy_boost must be 1-10 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, CaffeineEvent):
            errors.append("Event is not a CaffeineEvent")
            return errors

        if event.caffeine_mg is not None and event.caffeine_mg < 0:
            errors.append(f"caffeine_mg must be >= 0, got {event.caffeine_mg}")

        if event.energy_boost is not None and not (1 <= event.energy_boost <= 10):
            errors.append(f"energy_boost must be 1-10, got {event.energy_boost}")

        return errors
