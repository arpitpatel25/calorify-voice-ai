"""
Inactivity Monitor Component — detects prolonged silence in workout mode.

Tracks the time since the last user speech or AI response:
- At 5 minutes of inactivity: publishes INACTIVITY_WARNING event
  (the sound cue component or TTS speaks a check-in phrase)
- At 15 minutes of inactivity: publishes INACTIVITY_END event
  (the WebSocket handler should end the session)

Only active during workout mode — standard/onboarding conversations
don't have inactivity auto-end behaviour.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    Event,
    EventType,
    LLMCompleteEvent,
    STTCommitEvent,
)

logger = logging.getLogger(__name__)

# Inactivity thresholds in seconds
WARNING_THRESHOLD_SECONDS = 5 * 60   # 5 minutes
AUTO_END_THRESHOLD_SECONDS = 15 * 60  # 15 minutes

# How often to check for inactivity
CHECK_INTERVAL_SECONDS = 10


class InactivityWarningEvent(Event):
    """Published when inactivity warning threshold is reached."""

    type: EventType  # Will use a generic approach since we don't want to modify events.py

    def __init__(self, minutes_inactive: float = 0.0, **kwargs):
        # Use ERROR type as a carrier — the component field identifies it
        super().__init__(type=EventType.ERROR, **kwargs)
        self.minutes_inactive = minutes_inactive
        self.component = "inactivity_monitor"
        self.error = f"inactivity_warning:{minutes_inactive:.1f}"
        self.recoverable = True


class InactivityEndEvent(Event):
    """Published when auto-end threshold is reached."""

    def __init__(self, minutes_inactive: float = 0.0, **kwargs):
        super().__init__(type=EventType.ERROR, **kwargs)
        self.minutes_inactive = minutes_inactive
        self.component = "inactivity_monitor"
        self.error = f"inactivity_end:{minutes_inactive:.1f}"
        self.recoverable = False


class InactivityMonitorComponent:
    """Monitors for prolonged inactivity during workout sessions.

    Resets the inactivity timer on:
    - User speech (STT_COMMIT)
    - AI response (LLM_COMPLETE)

    At 5 min: speaks a check-in via the TTS speak function.
    At 15 min: signals session should end.
    """

    def __init__(
        self,
        event_bus: EventBus,
        tts_speak_fn: Optional[object] = None,
        on_auto_end: Optional[object] = None,
        warning_seconds: int = WARNING_THRESHOLD_SECONDS,
        auto_end_seconds: int = AUTO_END_THRESHOLD_SECONDS,
        check_interval_seconds: int = CHECK_INTERVAL_SECONDS,
    ) -> None:
        """
        Args:
            event_bus: The pipeline event bus.
            tts_speak_fn: Async callable(text) to speak a warning phrase.
            on_auto_end: Async callable() invoked when auto-end threshold is reached.
            warning_seconds: Seconds of inactivity before warning.
            auto_end_seconds: Seconds of inactivity before auto-end.
        """
        self.bus = event_bus
        self._tts_speak = tts_speak_fn
        self._on_auto_end = on_auto_end
        self._warning_seconds = warning_seconds
        self._auto_end_seconds = auto_end_seconds
        self._check_interval = check_interval_seconds

        self._last_activity_time: float = time.time()
        self._warning_sent: bool = False
        self._auto_end_triggered: bool = False
        self._paused: bool = False
        self._monitor_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        self.bus.subscribe(EventType.STT_COMMIT, self._on_activity)
        self.bus.subscribe(EventType.LLM_COMPLETE, self._on_activity)
        self._last_activity_time = time.time()
        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.debug("[INACTIVITY] Started (warn=%ds, end=%ds)",
                     self._warning_seconds, self._auto_end_seconds)

    async def stop(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None
        self.bus.unsubscribe(EventType.STT_COMMIT, self._on_activity)
        self.bus.unsubscribe(EventType.LLM_COMPLETE, self._on_activity)

    async def _on_activity(self, event: Event) -> None:
        """Reset the inactivity timer on any user or AI activity."""
        self._last_activity_time = time.time()
        self._warning_sent = False

    async def _monitor_loop(self) -> None:
        """Periodically check for inactivity."""
        while True:
            try:
                await asyncio.sleep(self._check_interval)

                if self._auto_end_triggered:
                    continue

                # Paused during session hibernation (WS disconnected,
                # awaiting reconnect). Don't fire warnings or auto-end
                # while the session is in grace.
                if self._paused:
                    continue

                inactive_seconds = time.time() - self._last_activity_time

                # Auto-end check (15 min)
                if inactive_seconds >= self._auto_end_seconds:
                    self._auto_end_triggered = True
                    minutes = inactive_seconds / 60
                    logger.info("[INACTIVITY] Auto-end triggered after %.1f minutes", minutes)

                    if self._tts_speak:
                        await self._tts_speak(
                            "Hey, it's been a while since I heard from you. "
                            "I'm going to end the session now. Talk to you next time!"
                        )

                    if self._on_auto_end:
                        await self._on_auto_end()
                    break

                # Warning check (5 min)
                if inactive_seconds >= self._warning_seconds and not self._warning_sent:
                    self._warning_sent = True
                    minutes = inactive_seconds / 60
                    logger.info("[INACTIVITY] Warning at %.1f minutes", minutes)

                    if self._tts_speak:
                        await self._tts_speak(
                            "Hey, you still there? Let me know if you need anything."
                        )

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("[INACTIVITY] Monitor error")

    def reset(self) -> None:
        """Manually reset the inactivity timer."""
        self._last_activity_time = time.time()
        self._warning_sent = False

    def pause(self) -> None:
        """Stop firing warnings and auto-end while the session is hibernated.

        The monitor loop keeps running but skips all checks. Call resume()
        to re-enable; the timer is reset on resume so a freshly reconnected
        user does not immediately trip a stale threshold.
        """
        self._paused = True
        logger.info("[INACTIVITY] Paused (session hibernating)")

    def resume(self) -> None:
        """Re-enable inactivity monitoring after a session resume.

        Resets the activity timer to "now" so the grace period spent
        hibernated does not count against the user.
        """
        self._last_activity_time = time.time()
        self._warning_sent = False
        self._paused = False
        logger.info("[INACTIVITY] Resumed (session active again)")

    @property
    def inactive_seconds(self) -> float:
        return time.time() - self._last_activity_time

    @property
    def warning_sent(self) -> bool:
        return self._warning_sent

    @property
    def auto_end_triggered(self) -> bool:
        return self._auto_end_triggered
