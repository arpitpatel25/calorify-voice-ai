"""
Turn Detector Component — determines if user has finished their turn.

Uses 4-state LLM-based grammar analysis:
DONE, MID_SENTENCE, THINKING, HIGH_CONFIDENCE_THINKING.

Replicated from fargate-voice-ai V3 with import path updates.
"""

from __future__ import annotations

import asyncio
import logging
import time
from enum import Enum
from typing import Any, Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    EventType,
    SpeechStartedEvent,
    STTCommitEvent,
    TTSStartedEvent,
    TurnAnalyzingEvent,
    TurnCompleteEvent,
    TurnIncompleteEvent,
)
from calorify.voice.llm.base import BaseLLMProvider

logger = logging.getLogger(__name__)


class UserState(Enum):
    DONE = "DONE"
    MID_SENTENCE = "MID_SENTENCE"
    THINKING = "THINKING"
    HIGH_CONFIDENCE_THINKING = "HIGH_CONFIDENCE_THINKING"


STATE_TIMEOUTS = {
    UserState.DONE: 0.0,
    UserState.MID_SENTENCE: 2.0,
    UserState.THINKING: 4.0,
    UserState.HIGH_CONFIDENCE_THINKING: 12.0,
}

TURN_DETECTION_PROMPT = '''You are a grammar-based turn detector. Your ONLY job is to determine if the user's utterance is grammatically complete.

User said: "{transcript}"

=== STATE DEFINITIONS ===

1. DONE - Grammatically complete utterance
   The sentence can stand on its own as a valid response. It has a subject and predicate (explicit or implied).
   - A noun phrase like "chicken sandwich" is COMPLETE (implies "I had chicken sandwich")
   - A single word answer like "nothing", "no", "yes" is COMPLETE
   - If it sounds even SLIGHTLY complete, mark it as DONE

2. MID_SENTENCE - Grammatically incomplete (clearly cut off)
   The sentence is clearly cut off mid-thought. It CANNOT stand on its own.
   - Ends with a dangling conjunction: "and", "or", "but"
   - Ends with a dangling preposition: "with", "for", "to", "from"
   - Ends with a dangling article: "a", "an", "the"
   - Ends with incomplete verb phrase: "I had", "I ate", "I was eating"
   - Ends with "also", "apart from that", "along with"

3. THINKING - Pure filler words only
   The utterance contains ONLY filler words with no substantive content.
   - Must be ONLY fillers like: uh, um, hmm, er, ah, well, so
   - No other meaningful words present

4. HIGH_CONFIDENCE_THINKING - Explicit request for time to think
   User EXPLICITLY asked for time, AND there's NO substantive content after it.
   - "let me think", "give me a moment", "hold on", "let me recall", "wait"
   - CRITICAL: If ANY content follows the thinking phrase, evaluate THAT content instead!

=== CRITICAL RULE FOR THINKING PHRASES ===

If the user says a thinking phrase FOLLOWED BY actual content, IGNORE the thinking phrase and evaluate the content:
- "let me think... I had rice" -> DONE (has complete answer after thinking)
- "let me think... I had rice and" -> MID_SENTENCE (incomplete after thinking)
- "let me think" -> HIGH_CONFIDENCE_THINKING (nothing after)

=== OUTPUT ===

Respond with ONLY one word: DONE, MID_SENTENCE, THINKING, or HIGH_CONFIDENCE_THINKING'''


class TurnDetectorComponent:
    """Determines if the user has finished their turn using LLM analysis."""

    def __init__(
        self,
        event_bus: EventBus,
        llm_provider: BaseLLMProvider,
        model: str = "llama-3.3-70b-versatile",
        timeout_secs: float = 0.5,
    ) -> None:
        self.bus = event_bus
        self.llm = llm_provider
        self.model = model
        self.timeout_secs = timeout_secs

        self._incomplete_buffer: str = ""
        self._speculation: Optional[Any] = None
        self._silence_timeout_task: Optional[asyncio.Task] = None
        self._current_user_state: UserState = UserState.DONE
        self._last_ai_message: str = ""
        self._last_user_message: str = ""
        # Voice-ID score forwarded from the most recent STTCommit so the
        # silence-timeout fallback path can attach it to TurnCompleteEvent.
        self._buffered_voice_score: Optional[float] = None

    async def start(self) -> None:
        self.bus.subscribe(EventType.STT_COMMIT, self._on_stt_commit)
        self.bus.subscribe(EventType.SPEECH_STARTED, self._on_speech_started)
        self.bus.subscribe(EventType.TTS_STARTED, self._on_tts_started)
        if not self.llm.is_connected:
            await self.llm.connect()
        logger.debug("[TURN-DETECTOR] Started")

    async def stop(self) -> None:
        if self._silence_timeout_task:
            self._silence_timeout_task.cancel()
            try:
                await self._silence_timeout_task
            except asyncio.CancelledError:
                pass
            self._silence_timeout_task = None
        self.bus.unsubscribe(EventType.STT_COMMIT, self._on_stt_commit)
        self.bus.unsubscribe(EventType.SPEECH_STARTED, self._on_speech_started)
        self.bus.unsubscribe(EventType.TTS_STARTED, self._on_tts_started)

    def set_speculation(self, speculation: Any) -> None:
        self._speculation = speculation

    async def _on_speech_started(self, event: SpeechStartedEvent) -> None:
        self._cancel_silence_timeout()

    async def _on_tts_started(self, event: TTSStartedEvent) -> None:
        self._last_ai_message = event.text

    async def _on_stt_commit(self, event: STTCommitEvent) -> None:
        if not event.text:
            return

        # Skip if speculation already handled this commit
        if self._speculation and self._speculation.used_for_commit:
            self._speculation.clear_used_flag()
            return

        full_text = self.get_full_transcript(event.text)
        await self.bus.publish(TurnAnalyzingEvent(text=full_text))

        user_state, confidence = await self.check_turn_complete(full_text)
        self._current_user_state = user_state

        if user_state == UserState.DONE:
            self._cancel_silence_timeout()
            self._incomplete_buffer = ""
            await self.bus.publish(
                TurnCompleteEvent(
                    text=full_text,
                    confidence=confidence,
                    user_state=user_state.value,
                    voice_score=event.voice_score,
                )
            )
            self._last_user_message = full_text
            self._buffered_voice_score = None
            logger.info("[TURN] Complete (%s): \"%s\"", user_state.value, full_text)
        else:
            self._incomplete_buffer = full_text
            self._buffered_voice_score = event.voice_score
            state_timeout = STATE_TIMEOUTS.get(user_state, 2.0)
            await self.bus.publish(
                TurnIncompleteEvent(
                    text=full_text,
                    confidence=confidence,
                    reason=user_state.value,
                    user_state=user_state.value,
                )
            )
            logger.info(
                "[TURN] %s (waiting %.1fs): \"%s\"",
                user_state.value,
                state_timeout,
                full_text,
            )
            self._start_silence_timeout(full_text, state_timeout)

    def get_full_transcript(self, new_text: str) -> str:
        if self._incomplete_buffer:
            return f"{self._incomplete_buffer} {new_text}".strip()
        return new_text.strip()

    @property
    def incomplete_buffer(self) -> str:
        return self._incomplete_buffer

    def clear_buffer(self) -> None:
        self._incomplete_buffer = ""
        self._cancel_silence_timeout()

    def _start_silence_timeout(self, buffered_text: str, timeout_secs: float) -> None:
        self._cancel_silence_timeout()
        self._silence_timeout_task = asyncio.create_task(
            self._on_silence_timeout(buffered_text, timeout_secs)
        )

    def _cancel_silence_timeout(self) -> None:
        if self._silence_timeout_task:
            self._silence_timeout_task.cancel()
            self._silence_timeout_task = None

    async def _on_silence_timeout(self, buffered_text: str, timeout_secs: float) -> None:
        try:
            await asyncio.sleep(timeout_secs)
            if self._incomplete_buffer == buffered_text and buffered_text:
                logger.info(
                    "[TURN] Timeout (%.1fs, state=%s): \"%s\"",
                    timeout_secs,
                    self._current_user_state.value,
                    buffered_text,
                )
                self._incomplete_buffer = ""
                voice_score = self._buffered_voice_score
                self._buffered_voice_score = None
                await self.bus.publish(
                    TurnCompleteEvent(
                        text=buffered_text,
                        confidence=0.6,
                        user_state=self._current_user_state.value,
                        voice_score=voice_score,
                    )
                )
                self._last_user_message = buffered_text
        except asyncio.CancelledError:
            pass

    async def check_turn_complete(
        self,
        transcript: str,
        context: Optional[str] = None,
    ) -> tuple[UserState, float]:
        prompt = TURN_DETECTION_PROMPT.format(transcript=transcript)
        start_time = time.time()

        try:
            response = await asyncio.wait_for(
                self.llm.complete(
                    prompt=prompt,
                    max_tokens=10,
                    temperature=0.0,
                    model=self.model,
                ),
                timeout=self.timeout_secs,
            )

            answer = response.strip().upper().replace(" ", "_")

            if "HIGH_CONFIDENCE_THINKING" in answer or "HIGH-CONFIDENCE-THINKING" in answer:
                return UserState.HIGH_CONFIDENCE_THINKING, 0.90
            elif "MID_SENTENCE" in answer or "MID-SENTENCE" in answer:
                return UserState.MID_SENTENCE, 0.85
            elif "THINKING" in answer:
                return UserState.THINKING, 0.85
            elif "DONE" in answer:
                return UserState.DONE, 0.85
            else:
                logger.warning("[TURN-DETECTOR] Unexpected: '%s', defaulting to DONE", answer)
                return UserState.DONE, 0.5

        except asyncio.TimeoutError:
            logger.warning("[TURN-DETECTOR] Timeout, defaulting to DONE")
            return UserState.DONE, 0.5
        except Exception:
            logger.exception("[TURN-DETECTOR] Error, defaulting to DONE")
            return UserState.DONE, 0.5
