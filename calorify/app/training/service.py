"""
Training service — validation and business logic for training events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.training.schema import TrainingEvent

logger = logging.getLogger(__name__)


class TrainingService(BaseService):
    """Service layer for training events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate training-specific business rules.

        Rules:
        - duration_minutes must be >= 0 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, TrainingEvent):
            errors.append("Event is not a TrainingEvent")
            return errors

        if event.duration_minutes is not None and event.duration_minutes < 0:
            errors.append(f"duration_minutes must be >= 0, got {event.duration_minutes}")

        return errors
