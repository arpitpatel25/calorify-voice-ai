"""
Recovery module — wires schema, repository, and service into a BaseModule.

This module is unique in exposing two event types:
- RecoveryCheckinEvent (primary) — how the user feels
- RecoveryActionEvent (secondary) — what recovery actions were taken
"""

from __future__ import annotations

from typing import Any, Type

from calorify.core.base_module import BaseModule
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName
from calorify.app.recovery.repository import (
    RecoveryCheckinRepository,
    RecoveryActionRepository,
)
from calorify.app.recovery.schema import (
    RecoveryCheckinEvent,
    RecoveryActionEvent,
    RecoveryCheckinEventLLMResponse,
    RecoveryActionEventLLMResponse,
    RecoveryCombinedEventLLMResponse,
    RecoveryMemory,
)
from calorify.app.recovery.service import RecoveryService


class RecoveryModule(BaseModule):
    """Concrete module implementation for recovery tracking.

    Exposes two event schemas and two repositories to support both
    recovery check-ins and recovery actions.
    """

    @property
    def name(self) -> ModuleName:
        return ModuleName.RECOVERY

    @property
    def display_name(self) -> str:
        return "Recovery"

    @property
    def description(self) -> str:
        return (
            "Recovery check-ins (soreness, fatigue, readiness to train) and recovery "
            "actions (stretching, foam rolling, ice bath, massage). Examples: 'feeling "
            "really sore in my legs today', 'did 20 minutes of foam rolling', 'my "
            "readiness to train is about 7 out of 10'"
        )

    @property
    def llm_response_schema(self) -> Type[RecoveryCombinedEventLLMResponse]:
        """Return the combined schema so the extraction pipeline can capture
        both check-ins AND actions in a single LLM call."""
        return RecoveryCombinedEventLLMResponse

    @property
    def checkin_llm_response_schema(self) -> Type[RecoveryCheckinEventLLMResponse]:
        """Per-type schema for check-ins (used by manual API / tests)."""
        return RecoveryCheckinEventLLMResponse

    @property
    def action_llm_response_schema(self) -> Type[RecoveryActionEventLLMResponse]:
        """Per-type schema for actions (used by manual API / tests)."""
        return RecoveryActionEventLLMResponse

    @property
    def event_schema(self) -> Type[RecoveryCheckinEvent]:
        """Primary event schema — recovery check-ins."""
        return RecoveryCheckinEvent

    @property
    def action_event_schema(self) -> Type[RecoveryActionEvent]:
        """Secondary event schema — recovery actions."""
        return RecoveryActionEvent

    @property
    def memory_schema(self) -> Type[RecoveryMemory]:
        return RecoveryMemory

    def create_repository(self, db: Any) -> RecoveryCheckinRepository:
        """Create the primary repository for recovery check-ins."""
        return RecoveryCheckinRepository(db)

    def create_action_repository(self, db: Any) -> RecoveryActionRepository:
        """Create the secondary repository for recovery actions."""
        return RecoveryActionRepository(db)

    def create_service(self, repo: BaseRepository) -> RecoveryService:  # type: ignore[type-arg]
        return RecoveryService(repo)
