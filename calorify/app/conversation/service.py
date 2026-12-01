"""
ConversationService — session lifecycle management for voice conversations.

Handles: creating new sessions (standard / workout / onboarding),
concurrent session prevention, workout phase transitions, and session
finalisation.

This service is used by the voice pipeline WebSocket handler.
It does NOT contain voice-pipeline logic — only conversation document
lifecycle and state transitions.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.repository import ConversationRepository
from calorify.app.conversation.schema import (
    Conversation,
    ConversationChannel,
    ConversationMode,
    ConversationStatus,
    PreConversationSnapshot,
    WorkoutPhase,
    WorkoutState,
)

logger = logging.getLogger(__name__)


class ConversationService:
    """Manages conversation session lifecycle."""

    def __init__(self, db: Database) -> None:
        self.repo = ConversationRepository(db)

    # ------------------------------------------------------------------
    # Session creation
    # ------------------------------------------------------------------

    def start_session(
        self,
        *,
        user_id: str,
        mode: ConversationMode,
        user_timezone: Optional[str] = None,
        pre_conversation_context: Optional[PreConversationSnapshot] = None,
        training_type_hint: Optional[str] = None,
    ) -> str:
        """Create a new conversation session.

        1. Abandons any existing active sessions for the user.
        2. Creates a new Conversation document.
        3. Returns the new conversation_id.

        Args:
            user_id: The authenticated user.
            mode: standard, workout, or onboarding.
            user_timezone: IANA timezone string from the client.
            pre_conversation_context: Snapshot from pre-conversation phase.
            training_type_hint: From Twilio customParameters (workout mode).

        Returns:
            The string ID of the newly created conversation document.
        """
        # Step 1: Abandon stale sessions
        abandoned = self.repo.abandon_active_sessions(user_id)
        if abandoned:
            logger.info(
                "Abandoned %d stale session(s) before starting new one for user %s",
                abandoned,
                user_id,
            )

        # Step 2: Build conversation document
        channel = (
            ConversationChannel.WORKOUT_SESSION
            if mode == ConversationMode.WORKOUT
            else ConversationChannel.VOICE_CALL
        )

        workout_state: Optional[WorkoutState] = None
        if mode == ConversationMode.WORKOUT:
            workout_state = WorkoutState(
                phase=WorkoutPhase.PRE_WORKOUT,
                training_type_hint=training_type_hint,
            )

        conversation = Conversation(
            user_id=user_id,
            status=ConversationStatus.ACTIVE,
            channel=channel,
            mode=mode,
            user_timezone=user_timezone,
            pre_conversation_context=(
                pre_conversation_context or PreConversationSnapshot()
            ),
            workout_state=workout_state,
        )

        # Step 3: Persist
        conversation_id = self.repo.create(conversation)
        logger.info(
            "Started %s session %s for user %s",
            mode.value,
            conversation_id,
            user_id,
        )
        return conversation_id

    # ------------------------------------------------------------------
    # Session retrieval
    # ------------------------------------------------------------------

    def get_active_session(self, user_id: str) -> Optional[Conversation]:
        """Return the currently active conversation for a user, or None."""
        return self.repo.get_active_by_user(user_id)

    def get_session(self, conversation_id: str) -> Optional[Conversation]:
        """Return a conversation by ID, or None."""
        return self.repo.get_by_id(conversation_id)

    # ------------------------------------------------------------------
    # Workout phase transitions
    # ------------------------------------------------------------------

    def transition_workout_phase(
        self,
        conversation_id: str,
        new_phase: WorkoutPhase,
    ) -> bool:
        """Transition a workout conversation to a new phase.

        Valid transitions:
            pre_workout → ambient
            ambient → ending

        Returns True if the transition was applied.
        """
        return self.repo.update(
            conversation_id,
            {"workout_state.phase": new_phase.value},
        )

    # ------------------------------------------------------------------
    # State persistence
    # ------------------------------------------------------------------

    def flush_workout_state(
        self,
        conversation_id: str,
        workout_state: WorkoutState,
    ) -> bool:
        """Persist in-memory WorkoutState to MongoDB.

        Called periodically (every ~60s) and on session end.
        Serialises the Pydantic model to a plain dict for storage.
        """
        state_dict = workout_state.model_dump(mode="json")
        return self.repo.flush_workout_state(conversation_id, state_dict)

    def append_speech_chunk(
        self,
        conversation_id: str,
        speaker: str,
        text: str,
        sequence_number: int,
        duration_seconds: Optional[float] = None,
    ) -> bool:
        """Append a transcript turn to the conversation."""
        chunk = {
            "sequence_number": sequence_number,
            "speaker": speaker,
            "text": text,
            "timestamp": datetime.now(timezone.utc),
        }
        if duration_seconds is not None:
            chunk["duration_seconds"] = duration_seconds
        return self.repo.append_speech_chunk(conversation_id, chunk)

    # ------------------------------------------------------------------
    # Session end
    # ------------------------------------------------------------------

    def end_session(
        self,
        conversation_id: str,
        *,
        status: str = "completed",
        metrics: Optional[dict[str, Any]] = None,
        workout_state: Optional[WorkoutState] = None,
    ) -> bool:
        """Finalize a conversation session.

        Sets status, ended_at, duration_minutes, and optionally flushes
        final WorkoutState and metrics.

        Args:
            conversation_id: The conversation to end.
            status: ``completed`` or ``abandoned``.
            metrics: Optional metrics dict to persist.
            workout_state: Final WorkoutState to flush (workout mode).

        Returns:
            True if the session was found and updated.
        """
        # Flush final workout state first (if provided)
        if workout_state is not None:
            self.flush_workout_state(conversation_id, workout_state)

        return self.repo.end_conversation(
            conversation_id,
            status=status,
            metrics=metrics,
        )
