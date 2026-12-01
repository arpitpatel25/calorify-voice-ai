"""
Mental State service — validation and business logic for mental state events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.mental_state.schema import MentalStateEvent

logger = logging.getLogger(__name__)


class MentalStateService(BaseService):
    """Service layer for mental state events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate mental-state-specific business rules.

        Rules:
        - anxiety_level must be 1-10 when provided.
        - motivation_level must be 1-10 when provided.
        - focus_level must be 1-10 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, MentalStateEvent):
            errors.append("Event is not a MentalStateEvent")
            return errors

        if event.anxiety_level is not None and not 1 <= event.anxiety_level <= 10:
            errors.append(f"anxiety_level must be between 1 and 10, got {event.anxiety_level}")

        if event.motivation_level is not None and not 1 <= event.motivation_level <= 10:
            errors.append(
                f"motivation_level must be between 1 and 10, got {event.motivation_level}"
            )

        if event.focus_level is not None and not 1 <= event.focus_level <= 10:
            errors.append(f"focus_level must be between 1 and 10, got {event.focus_level}")

        return errors
