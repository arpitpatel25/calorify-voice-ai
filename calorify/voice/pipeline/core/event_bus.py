"""
Event Bus for the voice pipeline.

Central message broker that components use to communicate.
All events flow through this bus — no direct component dependencies.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Optional

from calorify.voice.pipeline.core.events import Event, EventType

logger = logging.getLogger(__name__)

EventHandler = Callable[[Event], Coroutine[Any, Any, None]]


@dataclass
class EventRecord:
    """Record of an event for history/debugging."""

    event: Event
    handled_by: list[str] = field(default_factory=list)


class EventBus:
    """Central event bus for pipeline communication.

    Features:
    - Async publish/subscribe
    - Multiple handlers per event type
    - Sync publish for callback contexts (STT provider callbacks)
    - Event history for debugging
    """

    def __init__(self, history_size: int = 100) -> None:
        self._handlers: dict[EventType, list[EventHandler]] = defaultdict(list)
        self._history: list[EventRecord] = []
        self._history_size = history_size
        self._queue: asyncio.Queue[Event] = asyncio.Queue()
        self._running = False
        self._process_task: Optional[asyncio.Task] = None

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Subscribe a handler to an event type."""
        self._handlers[event_type].append(handler)
        logger.debug("Subscribed %s to %s", handler.__name__, event_type.name)

    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Unsubscribe a handler from an event type."""
        if handler in self._handlers[event_type]:
            self._handlers[event_type].remove(handler)

    async def publish(self, event: Event) -> None:
        """Publish an event and wait for all handlers to complete."""
        handlers = self._handlers.get(event.type, [])
        record = EventRecord(event=event)

        for handler in handlers:
            try:
                await handler(event)
                record.handled_by.append(handler.__name__)
            except Exception:
                logger.exception("Handler %s error on %s", handler.__name__, event.type.name)

        self._add_to_history(record)

    def publish_sync(self, event: Event) -> None:
        """Queue an event for async processing (non-blocking).

        Use this from sync callbacks (e.g. STT provider callbacks).
        """
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("Queue full, dropping %s", event.type.name)

    async def start(self) -> None:
        """Start the event bus processing loop."""
        if self._running:
            return
        self._running = True
        self._process_task = asyncio.create_task(self._process_loop())
        logger.debug("EventBus started")

    async def stop(self) -> None:
        """Stop the event bus processing loop."""
        self._running = False
        if self._process_task:
            self._process_task.cancel()
            try:
                await self._process_task
            except asyncio.CancelledError:
                pass
            self._process_task = None
        logger.debug("EventBus stopped")

    async def _process_loop(self) -> None:
        """Process queued events from publish_sync calls."""
        while self._running:
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=0.1)
                await self.publish(event)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("EventBus process loop error")

    def _add_to_history(self, record: EventRecord) -> None:
        self._history.append(record)
        if len(self._history) > self._history_size:
            self._history.pop(0)

    def get_history(self, event_type: Optional[EventType] = None) -> list[EventRecord]:
        if event_type is None:
            return list(self._history)
        return [r for r in self._history if r.event.type == event_type]

    def clear_history(self) -> None:
        self._history.clear()

    @property
    def handler_count(self) -> int:
        return sum(len(h) for h in self._handlers.values())
