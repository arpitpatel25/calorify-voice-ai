"""
Body Composition service — validation and business logic for body composition events.
"""

from __future__ import annotations

import logging

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.body_composition.schema import BodyCompositionEvent

logger = logging.getLogger(__name__)

# Top-level numeric fields that must be >= 0 when provided.
_TOP_LEVEL_NUMERIC_FIELDS = (
    "weight_kg",
    "weight_lbs",
    "body_fat_percentage",
)

# Nested measurement fields (inside BodyMeasurements) that must be >= 0.
_MEASUREMENT_FIELDS = (
    "waist_cm",
    "waist_inches",
    "chest_cm",
    "chest_inches",
    "hips_cm",
    "hips_inches",
    "arms_cm",
    "arms_inches",
    "thighs_cm",
    "thighs_inches",
    "neck_cm",
    "neck_inches",
)


class BodyCompositionService(BaseService):
    """Service layer for body composition events with module-specific validation."""

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate body-composition-specific business rules.

        Rules:
        - All numeric measurement fields must be >= 0 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, BodyCompositionEvent):
            errors.append("Event is not a BodyCompositionEvent")
            return errors

        for field_name in _TOP_LEVEL_NUMERIC_FIELDS:
            value = getattr(event, field_name)
            if value is not None and value < 0:
                errors.append(f"{field_name} must be >= 0, got {value}")

        for field_name in _MEASUREMENT_FIELDS:
            value = getattr(event.measurements, field_name, None)
            if value is not None and value < 0:
                errors.append(f"measurements.{field_name} must be >= 0, got {value}")

        return errors
