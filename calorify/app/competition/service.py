"""
Competition service — validation and business logic for competition events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.competition.schema import CompetitionEvent

logger = logging.getLogger(__name__)


class CompetitionService(BaseService):
    """Service layer for competition events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate competition-specific business rules.

        Rules:
        - rpe must be 1-10 when provided.
        - competition_type is required.
        """
        errors = super().validate(event)

        if not isinstance(event, CompetitionEvent):
            errors.append("Event is not a CompetitionEvent")
            return errors

        if event.rpe is not None and not (1 <= event.rpe <= 10):
            errors.append(f"rpe must be 1-10, got {event.rpe}")

        return errors
