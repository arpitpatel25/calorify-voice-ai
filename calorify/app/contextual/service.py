"""
Contextual service — validation and business logic for contextual events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.contextual.schema import ContextualEvent

logger = logging.getLogger(__name__)


class ContextualService(BaseService):
    """Service layer for contextual events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate contextual-specific business rules.

        No custom validation rules beyond base validation.
        """
        errors = super().validate(event)

        if not isinstance(event, ContextualEvent):
            errors.append("Event is not a ContextualEvent")
            return errors

        return errors
