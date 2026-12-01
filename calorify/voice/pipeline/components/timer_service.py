"""
Timer Service Component — manages countdown timers for workout mode.

Subscribes to TOOL_RESULT events for ``start_timer``.
Runs async countdown tasks that publish:
- TimerStartedEvent on start
- TimerAlertEvent at (total - 15) seconds (warning)
- TimerAlertEvent at 0 seconds (done)
- TimerCancelledEvent if a new timer replaces an in-flight one

Each timer has a stable ``timer_id`` so subscribers (UIEventEmitter)
can correlate started → warning → done → cancelled.

The UIEventEmitter subscribes to these events and forwards them as
JSON UI events to the WebSocket. No TTS audio is generated here.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    EventType,
    TimerAlertEvent,
    TimerCancelledEvent,
    TimerStartedEvent,
    ToolResultEvent,
)

logger = logging.getLogger(__name__)

WARNING_BEFORE_SECONDS = 15


def _new_timer_id() -> str:
    """Generate a short, unique timer id."""
    return f"rt_{secrets.token_hex(4)}"


class TimerServiceComponent:
    """Manages countdown timers triggered by the start_timer tool."""

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self._timer_task: Optional[asyncio.Task] = None
        self._timer_seconds: int = 0
        self._timer_id: Optional[str] = None

    async def start(self) -> None:
        self.bus.subscribe(EventType.TOOL_RESULT, self._on_tool_result)
        logger.debug("[TIMER-SERVICE] Started")

    async def stop(self) -> None:
        await self._cancel_timer(notify=False)
        self.bus.unsubscribe(EventType.TOOL_RESULT, self._on_tool_result)

    async def _on_tool_result(self, event: ToolResultEvent) -> None:
        if event.tool_name != "start_timer":
            return
        if event.is_error:
            return

        seconds = event.result.get("seconds", 0)
        if seconds <= 0:
            return

        # Cancel any existing timer (notify subscribers so the UI dismisses
        # the old countdown) then start a fresh one.
        await self._cancel_timer(notify=True)
        self._timer_id = _new_timer_id()
        self._timer_seconds = seconds
        self._timer_task = asyncio.create_task(self._run_countdown(seconds, self._timer_id))

        await self.bus.publish(
            TimerStartedEvent(timer_id=self._timer_id, total_seconds=seconds)
        )
        logger.info(
            "[TIMER-SERVICE] Started %ds countdown (id=%s)",
            seconds,
            self._timer_id,
        )

    async def _run_countdown(self, total_seconds: int, timer_id: str) -> None:
        """Run the countdown, publishing alerts at key moments."""
        try:
            warning_at = total_seconds - WARNING_BEFORE_SECONDS

            if warning_at > 0:
                await asyncio.sleep(warning_at)
                await self.bus.publish(
                    TimerAlertEvent(
                        timer_id=timer_id,
                        alert_type="warning",
                        seconds_remaining=WARNING_BEFORE_SECONDS,
                    )
                )
                logger.info(
                    "[TIMER-SERVICE] %ds remaining (id=%s)",
                    WARNING_BEFORE_SECONDS,
                    timer_id,
                )
                await asyncio.sleep(WARNING_BEFORE_SECONDS)
            else:
                # Timer is shorter than warning threshold — just wait.
                await asyncio.sleep(total_seconds)

            await self.bus.publish(
                TimerAlertEvent(
                    timer_id=timer_id,
                    alert_type="done",
                    seconds_remaining=0,
                )
            )
            logger.info("[TIMER-SERVICE] Timer done (id=%s)", timer_id)

        except asyncio.CancelledError:
            logger.info("[TIMER-SERVICE] Timer cancelled (id=%s)", timer_id)

    async def _cancel_timer(self, *, notify: bool) -> None:
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
            if notify and self._timer_id:
                await self.bus.publish(TimerCancelledEvent(timer_id=self._timer_id))
        self._timer_task = None
        self._timer_seconds = 0
        self._timer_id = None

    @property
    def is_running(self) -> bool:
        return self._timer_task is not None and not self._timer_task.done()

    @property
    def timer_seconds(self) -> int:
        return self._timer_seconds

    @property
    def timer_id(self) -> Optional[str]:
        return self._timer_id
