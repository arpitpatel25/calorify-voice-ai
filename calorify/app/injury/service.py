"""
Injury service — validation and business logic for injury events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.injury.schema import InjuryEvent

logger = logging.getLogger(__name__)


class InjuryService(BaseService):
    """Service layer for injury events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate injury-specific business rules.

        Rules:
        - pain_level must be between 1 and 10 (enforced by Pydantic Field).
        """
        errors = super().validate(event)

        if not isinstance(event, InjuryEvent):
            errors.append("Event is not an InjuryEvent")
            return errors

        return errors
