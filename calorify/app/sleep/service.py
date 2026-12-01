"""
Sleep service — validation, deduplication, and business logic for sleep events.

Deduplication rule: one main sleep per calendar day per user. Naps
(``nap=True``) are exempt — multiple naps per day are allowed.

When a second main sleep event is created for the same day, the
incoming data is **merged** into the existing event:
  - Non-null incoming fields overwrite existing fields (latest wins).
  - Null incoming fields leave the existing value untouched.
  - ``updated_at`` is refreshed.
  - The original ``event_id`` is returned so callers behave as if the
    create succeeded (idempotent from their perspective).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from calorify.core.base_event import BaseEvent
from calorify.core.base_service import BaseService
from calorify.core.enums import EventSource
from calorify.app.sleep.schema import SleepEvent
from calorify.app.sleep.repository import SleepRepository

logger = logging.getLogger(__name__)

# Fields eligible for merge. System fields (user_id, module, logged_via,
# conversation_id, created_at, etc.) are never overwritten.
_MERGEABLE_FIELDS = [
    "bedtime",
    "wake_time",
    "duration_hours",
    "time_to_fall_asleep_minutes",
    "sleep_quality",
    "restfulness",
    "deep_sleep_quality",
    "disruptions",
    "total_disruptions",
    "environment",
    "nap",
    "notes",
]


class SleepService(BaseService):
    """Service layer for sleep events with module-specific validation
    and one-main-sleep-per-day deduplication."""

    repo: SleepRepository  # narrower type for IDE hints

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate(self, event: BaseEvent) -> list[str]:
        """Validate sleep-specific business rules.

        Rules:
        - duration_hours must be >= 0 when provided.
        """
        errors = super().validate(event)

        if not isinstance(event, SleepEvent):
            errors.append("Event is not a SleepEvent")
            return errors

        if event.duration_hours is not None and event.duration_hours < 0:
            errors.append(f"duration_hours must be >= 0, got {event.duration_hours}")

        return errors

    # ------------------------------------------------------------------
    # Create (with deduplication)
    # ------------------------------------------------------------------

    def create(
        self,
        event_data: dict[str, Any],
        user_id: str,
        source: EventSource = EventSource.MANUAL,
    ) -> str:
        """Create a sleep event, merging into an existing main sleep if
        one already exists for the same calendar day.

        Naps (``nap=True`` in *event_data*) bypass dedup entirely.
        """
        # Naps are always created fresh — no dedup.
        if event_data.get("nap") is True:
            return super().create(event_data, user_id, source)

        # Resolve the event date from the incoming data so we can look
        # up existing events on the same calendar day.
        event_date = self._resolve_event_date(event_data)

        # Check for an existing main sleep on this date.
        existing = self.repo.find_main_sleep_for_date(user_id, event_date)

        if existing is not None:
            updates = self._build_merge_updates(existing, event_data, source)
            self.repo.update(existing.id, updates)
            logger.info(
                "[SLEEP-DEDUP] Merged into existing event %s for user %s "
                "(date=%s, source=%s, fields_updated=%s)",
                existing.id,
                user_id,
                event_date.date(),
                source.value,
                list(updates.keys()),
            )
            return existing.id

        # No existing event — create normally.
        return super().create(event_data, user_id, source)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_event_date(event_data: dict[str, Any]) -> datetime:
        """Extract a usable ``datetime`` from *event_data*.

        Handles the three shapes the field can arrive in:
        1. ``datetime`` object (already parsed by Pydantic or code).
        2. ISO-format string (from LLM extraction or API request).
        3. Missing — falls back to ``datetime.now(UTC)``.
        """
        raw = event_data.get("event_date")
        if raw is None:
            return datetime.now(timezone.utc)
        if isinstance(raw, datetime):
            return raw
        if isinstance(raw, str):
            try:
                dt = datetime.fromisoformat(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except (ValueError, TypeError):
                return datetime.now(timezone.utc)
        return datetime.now(timezone.utc)

    @staticmethod
    def _build_merge_updates(
        existing: SleepEvent,
        new_data: dict[str, Any],
        source: EventSource,
    ) -> dict[str, Any]:
        """Build a ``$set`` dict that merges *new_data* into *existing*.

        Rules:
        - Any non-null value in *new_data* overwrites the existing value
          (latest explicit value wins — the user is correcting or enriching).
        - Null / missing values in *new_data* leave existing values intact.
        - ``notes`` is appended (pipe-separated) rather than replaced, so
          context from both sources is preserved.
        - System bookkeeping fields are updated to reflect the merge.
        """
        updates: dict[str, Any] = {}

        for field in _MERGEABLE_FIELDS:
            new_val = new_data.get(field)
            if new_val is None:
                continue

            # Special handling for notes — append rather than overwrite
            # so context from both logging sessions is preserved.
            if field == "notes":
                existing_notes = existing.notes or ""
                if existing_notes and new_val not in existing_notes:
                    updates["notes"] = f"{existing_notes} | {new_val}"
                else:
                    updates["notes"] = new_val
                continue

            # Special handling for environment — merge sub-fields rather
            # than replacing the entire dict, so partial updates from
            # different sources accumulate.
            if field == "environment" and isinstance(new_val, dict):
                existing_env = {}
                if existing.environment:
                    existing_env = existing.environment.model_dump()
                for env_key, env_val in new_val.items():
                    if env_val is not None:
                        existing_env[env_key] = env_val
                updates["environment"] = existing_env
                continue

            # Special handling for disruptions — if new data provides
            # disruptions, replace entirely (the latest account of
            # disruptions is the most accurate).
            if field == "disruptions" and isinstance(new_val, list):
                if new_val:  # Only overwrite if non-empty
                    updates["disruptions"] = [
                        d.model_dump() if hasattr(d, "model_dump") else d
                        for d in new_val
                    ]
                continue

            # Default: latest non-null value wins.
            updates[field] = new_val

        # Bookkeeping
        updates["updated_at"] = datetime.now(timezone.utc)

        # Track that this event was enriched by a second source.
        # Don't overwrite the original logged_via — instead, store the
        # merge source so we know where the extra data came from.
        updates["last_merged_from"] = source.value

        return updates
