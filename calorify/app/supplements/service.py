"""
Supplements service — validation and business logic for supplement events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.supplements.schema import SupplementEvent

logger = logging.getLogger(__name__)


class SupplementsService(BaseService):
    """Service layer for supplement events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate supplement-specific business rules.

        Rules:
        - supplements_taken must contain at least one item.
        - Each item must have a non-empty supplement_name.
        """
        errors = super().validate(event)

        if not isinstance(event, SupplementEvent):
            errors.append("Event is not a SupplementEvent")
            return errors

        if not event.supplements_taken:
            errors.append("supplements_taken must contain at least one item")
        else:
            for i, item in enumerate(event.supplements_taken):
                if not item.supplement_name or not item.supplement_name.strip():
                    errors.append(f"supplements_taken[{i}].supplement_name must not be empty")

        return errors
