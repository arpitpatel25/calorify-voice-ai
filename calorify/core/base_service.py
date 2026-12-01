"""
BaseService — orchestrates validation, persistence, and retrieval
for a single module's events.

Queue integration is deferred to Phase 3; this layer is pure
validate-and-persist today.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from pydantic import ValidationError as PydanticValidationError

from calorify.core.base_event import BaseEvent
from calorify.core.base_repository import BaseRepository
from calorify.core.enums import EventSource
from calorify.core.exceptions import NotFoundError, ValidationError

logger = logging.getLogger(__name__)


class BaseService:
    """Thin service layer sitting between routes and the repository.

    Subclasses can override ``validate()`` to add module-specific rules.
    """

    def __init__(self, repository: BaseRepository) -> None:  # type: ignore[type-arg]
        self.repo = repository

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create(
        self,
        event_data: dict[str, Any],
        user_id: str,
        source: EventSource = EventSource.MANUAL,
    ) -> str:
        """Validate and persist a single event. Returns the new event id."""
        event_data["user_id"] = user_id
        event_data["logged_via"] = source

        try:
            event = self.repo.entity_class.model_validate(event_data)
        except PydanticValidationError as exc:
            raise ValidationError(
                message="Event validation failed",
                errors=[f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors()],
            ) from exc

        errors = self.validate(event)
        if errors:
            raise ValidationError(
                message="Event validation failed",
                errors=errors,
            )

        event_id = self.repo.create(event)
        logger.info(
            "Service created event %s for user %s via %s",
            event_id,
            user_id,
            source.value,
        )
        self._invalidate_check_in_context(user_id)
        return event_id

    def create_batch(
        self,
        events_data: list[dict[str, Any]],
        user_id: str,
        source: EventSource = EventSource.MANUAL,
    ) -> list[str]:
        """Validate and persist multiple events atomically.

        All events are validated before any are written.  If a single
        event fails validation the entire batch is rejected.
        """
        events: list[BaseEvent] = []
        all_errors: list[str] = []

        for idx, data in enumerate(events_data):
            data["user_id"] = user_id
            data["logged_via"] = source
            try:
                event = self.repo.entity_class.model_validate(data)
            except PydanticValidationError as exc:
                raise ValidationError(
                    message="Batch validation failed",
                    errors=[f"Event[{idx}].{e['loc'][-1]}: {e['msg']}" for e in exc.errors()],
                ) from exc
            errors = self.validate(event)
            if errors:
                all_errors.extend(f"Event[{idx}]: {err}" for err in errors)
            events.append(event)

        if all_errors:
            raise ValidationError(
                message="Batch validation failed",
                errors=all_errors,
            )

        event_ids = self.repo.create_many(events)
        logger.info(
            "Service created %d events for user %s via %s",
            len(event_ids),
            user_id,
            source.value,
        )
        return event_ids

    # ------------------------------------------------------------------
    # Validation (override in subclass)
    # ------------------------------------------------------------------

    def validate(self, event: BaseEvent) -> list[str]:
        """Return a list of human-readable validation error strings.

        An empty list means the event is valid.  Subclasses should call
        ``super().validate(event)`` and extend the result.
        """
        return []

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get(self, event_id: str) -> BaseEvent:
        """Fetch a single event by id. Raises NotFoundError if missing."""
        event = self.repo.get_by_id(event_id)
        if event is None:
            raise NotFoundError(
                entity=self.repo.collection_name,
                entity_id=event_id,
            )
        return event

    def list(
        self,
        user_id: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[BaseEvent]:
        """List events for a user with optional date range and pagination."""
        return self.repo.get_by_user(
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            skip=skip,
        )

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, event_id: str, updates: dict[str, Any], user_id: Optional[str] = None) -> bool:
        """Apply partial updates to an event. Raises NotFoundError if missing."""
        success = self.repo.update(event_id, updates)
        if not success:
            raise NotFoundError(
                entity=self.repo.collection_name,
                entity_id=event_id,
            )
        if user_id:
            self._invalidate_check_in_context(user_id)
        return True

    # ------------------------------------------------------------------
    # Delete (soft)
    # ------------------------------------------------------------------

    def delete(self, event_id: str, user_id: Optional[str] = None) -> bool:
        """Soft-delete an event. Raises NotFoundError if missing."""
        success = self.repo.soft_delete(event_id)
        if not success:
            raise NotFoundError(
                entity=self.repo.collection_name,
                entity_id=event_id,
            )
        logger.info("Service soft-deleted event %s", event_id)
        if user_id:
            self._invalidate_check_in_context(user_id)
        return True

    # ------------------------------------------------------------------
    # Cache invalidation
    # ------------------------------------------------------------------

    def _invalidate_check_in_context(self, user_id: str) -> None:
        """Mark the user's check-in context cache as stale.

        Called after every event create/update/delete so the next voice
        session builds fresh questions from current data. This is a
        lightweight MongoDB ``$set`` — never fails the calling operation.
        """
        try:
            from calorify.app.check_in_context.repository import (
                CheckInContextRepository,
            )
            CheckInContextRepository(self.repo.db).invalidate(user_id)
        except Exception:
            logger.debug(
                "Check-in context invalidation skipped for %s", user_id,
                exc_info=True,
            )
