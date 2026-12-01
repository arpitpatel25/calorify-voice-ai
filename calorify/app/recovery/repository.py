"""
Recovery repositories — CRUD operations against the ``RecoveryCheckin``
and ``RecoveryAction`` collections.

The recovery module is unique in having two separate event collections.
"""

from __future__ import annotations

from calorify.core.base_repository import BaseRepository
from calorify.app.recovery.schema import RecoveryCheckinEvent, RecoveryActionEvent


class RecoveryCheckinRepository(BaseRepository[RecoveryCheckinEvent]):
    """Repository for recovery check-in events."""

    collection_name: str = "RecoveryCheckin"
    entity_class = RecoveryCheckinEvent


class RecoveryActionRepository(BaseRepository[RecoveryActionEvent]):
    """Repository for recovery action events."""

    collection_name: str = "RecoveryAction"
    entity_class = RecoveryActionEvent
