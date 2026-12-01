"""
Nutrition service — validation and business logic for nutrition events.

Overrides delete() and update() to keep protein tracking in sync.
"""

from __future__ import annotations

import logging
from typing import Any

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.app.nutrition.schema import NutritionEvent, ProcessingStatus

logger = logging.getLogger(__name__)


class NutritionService(BaseService):
    """Service layer for nutrition events with module-specific validation.

    Hooks into delete and update to adjust daily protein tracking.
    """

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate nutrition-specific business rules."""
        errors = super().validate(event)

        if not isinstance(event, NutritionEvent):
            errors.append("Event is not a NutritionEvent")
            return errors

        if event.total_calories is not None and event.total_calories < 0:
            errors.append(f"total_calories must be >= 0, got {event.total_calories}")

        if not event.foods and event.processing_status == ProcessingStatus.COMPLETED:
            errors.append("At least one food item is required for completed events")

        return errors

    def delete(self, event_id: str) -> bool:
        """Soft-delete a nutrition event and remove its protein contribution.

        Also cascade-deletes any derived caffeine/alcohol/supplement events
        that were auto-created by the nutrition processor when this meal
        was first analysed (matched via ``derived_from_event_id``). Without
        this, deleting a meal would leave phantom coffee/beer/shake events
        in the user's day that can't be removed via the UI.
        """
        # Fetch the event before deleting to get protein and date
        event = self.repo.get_by_id(event_id)
        if event:
            self._remove_protein_for_event(event_id, event)

        # Cascade derived events BEFORE the parent is soft-deleted, so a
        # mid-cascade failure leaves the parent intact and the orphans
        # are easy to find for cleanup.
        self._cascade_delete_derived_events(event_id)

        return super().delete(event_id)

    def _cascade_delete_derived_events(self, parent_event_id: str) -> None:
        """Hard-delete every event in caffeine/alcohol/supplements
        collections that was derived from this meal.

        Hard delete (rather than soft) because derived events are
        wholly owned by the parent meal — they have no independent
        history to preserve. Same invariant the nutrition processor
        relies on for idempotent re-emit (see processor.py
        ``_clear_existing_derived_events``).

        Failures here are logged but never raised — the parent's own
        delete must always succeed even if cleanup leaves orphans.
        """
        try:
            for collection_name in (
                "CaffeineEvent",
                "AlcoholEvent",
                "SupplementEvent",
            ):
                result = self.repo.db[collection_name].delete_many(
                    {"derived_from_event_id": parent_event_id},
                )
                if result.deleted_count > 0:
                    logger.info(
                        "[NUTRITION] Cascade-deleted %d row(s) from %s "
                        "derived from meal %s",
                        result.deleted_count,
                        collection_name,
                        parent_event_id,
                    )
        except Exception as exc:
            logger.error(
                "[NUTRITION] Cascade-delete of derived events failed for %s: %s",
                parent_event_id, exc,
            )

    def update(self, event_id: str, updates: dict[str, Any]) -> bool:
        """Update a nutrition event. If protein changes, adjust tracking."""
        # Check if protein is being updated
        if "total_protein_g" in updates:
            event = self.repo.get_by_id(event_id)
            if event:
                # Remove old protein, will re-add new value after update
                self._remove_protein_for_event(event_id, event)

        result = super().update(event_id, updates)

        # If protein was updated, add the new value
        if result and "total_protein_g" in updates:
            new_protein = updates["total_protein_g"]
            if new_protein and new_protein > 0:
                event = self.repo.get_by_id(event_id)
                if event:
                    self._add_protein_for_event(event_id, event, new_protein)

        return result

    def _remove_protein_for_event(self, event_id: str, event: Any) -> None:
        """Remove protein contribution for an event from daily tracking."""
        try:
            from calorify.app.protein.service import remove_protein_for_event

            user_id = event.user_id
            event_date = event.event_date
            if user_id and event_date:
                remove_protein_for_event(user_id, event_id, event_date, self.repo.db)
        except Exception as exc:
            # Don't fail the delete/update if protein tracking has issues
            logger.error(
                "[NUTRITION] Failed to remove protein for event %s: %s",
                event_id, exc,
            )

    def _add_protein_for_event(
        self, event_id: str, event: Any, protein_g: float,
    ) -> None:
        """Add protein contribution for an event to daily tracking.

        Passes the event's own event_date so the bucket lands on the
        user's local day, matching what update_daily_protein originally
        wrote (and what remove_protein_for_event would later target).
        """
        try:
            from calorify.app.protein.service import update_daily_protein

            if event.user_id:
                update_daily_protein(
                    event.user_id,
                    event_id,
                    protein_g,
                    self.repo.db,
                    event_date=getattr(event, "event_date", None),
                )
        except Exception as exc:
            logger.error(
                "[NUTRITION] Failed to add protein for event %s: %s",
                event_id, exc,
            )
