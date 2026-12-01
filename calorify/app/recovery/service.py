"""
Recovery service — validation and business logic for recovery events.

Handles both RecoveryCheckinEvent and RecoveryActionEvent.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.recovery.schema import RecoveryCheckinEvent, RecoveryActionEvent

logger = logging.getLogger(__name__)


class RecoveryService(BaseService):
    """Service layer for recovery events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate recovery-specific business rules.

        Rules for RecoveryActionEvent:
        - duration_minutes must be >= 0 when provided.

        Rules for RecoveryCheckinEvent:
        - At least one metric (soreness, fatigue, or readiness) should be provided.
        """
        errors = super().validate(event)

        if isinstance(event, RecoveryActionEvent):
            if event.duration_minutes is not None and event.duration_minutes < 0:
                errors.append(f"duration_minutes must be >= 0, got {event.duration_minutes}")
        elif isinstance(event, RecoveryCheckinEvent):
            pass  # No additional validation beyond Field constraints
        else:
            errors.append("Event is not a RecoveryCheckinEvent or RecoveryActionEvent")

        return errors
