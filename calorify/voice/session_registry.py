"""
Session Registry — tracks active and hibernated voice sessions for resume.

When a WebSocket disconnects without an explicit end message, the session is
not immediately torn down. Instead, it enters an "awaiting reconnect" state
and stays in memory for a grace window (default 20 minutes). If the client
reconnects within the window with the same conversation_id, the session is
rebound to the new WebSocket and conversation continues as if nothing
happened. If the grace expires, the session is finalized (post-processing
runs, conversation is committed).

This is in-process state — it does not survive Fargate task restarts. For
the current user scale, that's an acceptable trade-off. Durable rehydration
across tasks can be added later by persisting snapshot state to Mongo.

Threading model: single asyncio event loop, no threads. We still use
asyncio locks to serialize state transitions on each entry because multiple
coroutines (grace timer, resume handler, explicit-end handler) can all race
to mutate the same entry.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)


# 20 minutes default grace; override via env for testing
DEFAULT_GRACE_SECONDS = int(os.environ.get("VOICE_RESUME_GRACE_SECONDS", "1200"))


class SessionState(str, Enum):
    """Lifecycle state of a registered session."""

    ACTIVE = "active"
    AWAITING_RECONNECT = "awaiting_reconnect"
    FINALIZING = "finalizing"
    FINALIZED = "finalized"


class ResumeError(str, Enum):
    """Reasons a resume attempt may fail. Sent to client as the `reason` field."""

    NOT_FOUND = "not_found"              # no such conversation_id in registry
    FORBIDDEN = "forbidden"              # user_id mismatch
    ALREADY_ACTIVE = "already_active"    # another socket is still bound
    CONVERSATION_FINALIZED = "conversation_finalized"  # grace expired / explicitly ended


class SessionEntry:
    """One session under management by the registry.

    Holds references to the live runtime objects (session, pipeline, engine)
    plus callbacks that the registry invokes during hibernate / resume /
    finalize state transitions. The ws_server owns the teardown logic and
    injects it here so the registry doesn't need to know about pipelines.
    """

    def __init__(
        self,
        *,
        conversation_id: str,
        user_id: str,
        session: Any,
        pipeline: Any,
        workout_engine: Optional[Any],
        finalize_cb: Callable[[], Awaitable[None]],
        on_hibernate: Optional[Callable[[], None]] = None,
        on_resume: Optional[Callable[[], None]] = None,
    ) -> None:
        self.conversation_id = conversation_id
        self.user_id = user_id
        self.session = session
        self.pipeline = pipeline
        self.workout_engine = workout_engine
        self.finalize_cb = finalize_cb
        self.on_hibernate = on_hibernate
        self.on_resume = on_resume

        self.state: SessionState = SessionState.ACTIVE
        self.registered_at: datetime = datetime.now(timezone.utc)
        self.disconnect_at: Optional[datetime] = None
        self.resume_count: int = 0
        self.grace_task: Optional[asyncio.Task] = None

        # Free-form scratchpad for the ws handler. The registry never reads
        # this — it exists so the handler can stash per-connection state
        # (e.g. a mutable `ws_holder` the bus subscribers read through) and
        # retrieve it again during a resume. Opaque to the registry.
        self.context: dict[str, Any] = {}

        # Serializes state transitions on this entry.
        self.lock: asyncio.Lock = asyncio.Lock()


class SessionRegistry:
    """In-memory map of conversation_id → SessionEntry with grace-window support."""

    def __init__(self) -> None:
        self._entries: dict[str, SessionEntry] = {}
        self._map_lock: asyncio.Lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    async def register(self, entry: SessionEntry) -> None:
        """Add a freshly started session to the registry."""
        async with self._map_lock:
            if entry.conversation_id in self._entries:
                logger.warning(
                    "[REGISTRY] Conversation %s already registered — overwriting",
                    entry.conversation_id,
                )
            self._entries[entry.conversation_id] = entry
        logger.info(
            "[REGISTRY] Registered conversation %s (user=%s, total=%d)",
            entry.conversation_id,
            entry.user_id,
            len(self._entries),
        )

    async def get(self, conversation_id: str) -> Optional[SessionEntry]:
        async with self._map_lock:
            return self._entries.get(conversation_id)

    async def _remove(self, conversation_id: str) -> None:
        async with self._map_lock:
            self._entries.pop(conversation_id, None)

    # ------------------------------------------------------------------
    # Hibernate / resume / finalize
    # ------------------------------------------------------------------

    async def hibernate(
        self,
        conversation_id: str,
        *,
        grace_seconds: int = DEFAULT_GRACE_SECONDS,
    ) -> bool:
        """Transition an active session to awaiting_reconnect.

        Starts the grace timer. If the timer fires, the session is
        finalized via `finalize_cb`. Returns True on successful hibernation,
        False if the session was not in a hibernatable state.
        """
        entry = await self.get(conversation_id)
        if entry is None:
            logger.info(
                "[REGISTRY] Cannot hibernate %s — not in registry",
                conversation_id,
            )
            return False

        async with entry.lock:
            if entry.state != SessionState.ACTIVE:
                logger.info(
                    "[REGISTRY] Cannot hibernate %s — state=%s",
                    conversation_id,
                    entry.state.value,
                )
                return False

            entry.state = SessionState.AWAITING_RECONNECT
            entry.disconnect_at = datetime.now(timezone.utc)

            # Run hibernation-time cleanup (pause inactivity monitor, drop
            # WS refs from audio callbacks, etc.) while holding the lock.
            if entry.on_hibernate is not None:
                try:
                    entry.on_hibernate()
                except Exception:
                    logger.exception(
                        "[REGISTRY] on_hibernate callback failed for %s",
                        conversation_id,
                    )

            entry.grace_task = asyncio.create_task(
                self._grace_expiry_worker(conversation_id, grace_seconds),
                name=f"grace-{conversation_id}",
            )

        logger.info(
            "[REGISTRY] Hibernated %s (grace=%ds, user=%s)",
            conversation_id,
            grace_seconds,
            entry.user_id,
        )
        return True

    async def _grace_expiry_worker(
        self,
        conversation_id: str,
        grace_seconds: int,
    ) -> None:
        """Sleep for grace_seconds, then finalize if still awaiting reconnect."""
        try:
            await asyncio.sleep(grace_seconds)
        except asyncio.CancelledError:
            # Resume or explicit-end cancelled us — this is expected.
            return

        entry = await self.get(conversation_id)
        if entry is None:
            return

        async with entry.lock:
            if entry.state != SessionState.AWAITING_RECONNECT:
                # Someone else already moved us out of the waiting state
                # (resume, explicit end, etc.). Nothing to do.
                return
            entry.state = SessionState.FINALIZING

        logger.info(
            "[REGISTRY] Grace expired for %s — finalizing conversation",
            conversation_id,
        )
        await self._run_finalize(entry)

    async def resume(
        self,
        conversation_id: str,
        user_id: str,
    ) -> tuple[Optional[SessionEntry], Optional[ResumeError]]:
        """Try to resume a hibernated session.

        Returns (entry, None) on success. Returns (None, reason) on failure,
        where reason is a ResumeError the caller can forward to the client.

        On success, the entry is transitioned back to ACTIVE, the grace timer
        is cancelled, and `on_resume` is called so the WS handler can re-bind
        its callbacks to the new WebSocket.
        """
        entry = await self.get(conversation_id)
        if entry is None:
            return None, ResumeError.NOT_FOUND

        async with entry.lock:
            if entry.user_id != user_id:
                logger.warning(
                    "[REGISTRY] Resume forbidden: conv=%s claimed_user=%s actual_user=%s",
                    conversation_id,
                    user_id,
                    entry.user_id,
                )
                return None, ResumeError.FORBIDDEN

            if entry.state == SessionState.ACTIVE:
                # Another connection is still bound. Reject — frontend should
                # not have two live sockets for the same conversation. If this
                # becomes a real scenario (e.g. zombie connection), we can
                # add takeover semantics later.
                logger.warning(
                    "[REGISTRY] Resume rejected: conv=%s is still ACTIVE",
                    conversation_id,
                )
                return None, ResumeError.ALREADY_ACTIVE

            if entry.state != SessionState.AWAITING_RECONNECT:
                # FINALIZING or FINALIZED — the conversation is done.
                logger.info(
                    "[REGISTRY] Resume rejected: conv=%s state=%s",
                    conversation_id,
                    entry.state.value,
                )
                return None, ResumeError.CONVERSATION_FINALIZED

            # Cancel grace timer.
            if entry.grace_task is not None and not entry.grace_task.done():
                entry.grace_task.cancel()
                try:
                    await entry.grace_task
                except asyncio.CancelledError:
                    pass
            entry.grace_task = None

            entry.state = SessionState.ACTIVE
            entry.disconnect_at = None
            entry.resume_count += 1

            if entry.on_resume is not None:
                try:
                    entry.on_resume()
                except Exception:
                    logger.exception(
                        "[REGISTRY] on_resume callback failed for %s",
                        conversation_id,
                    )

        logger.info(
            "[REGISTRY] Resumed %s (user=%s, resume_count=%d)",
            conversation_id,
            user_id,
            entry.resume_count,
        )
        return entry, None

    async def finalize_explicit(self, conversation_id: str) -> None:
        """Finalize a session immediately (client sent explicit end).

        This is the fast path — no grace timer. If a grace timer is already
        running (client disconnected then explicitly ended during grace),
        cancel it and finalize now.
        """
        entry = await self.get(conversation_id)
        if entry is None:
            return

        async with entry.lock:
            if entry.state in (SessionState.FINALIZING, SessionState.FINALIZED):
                return

            if entry.grace_task is not None and not entry.grace_task.done():
                entry.grace_task.cancel()
                try:
                    await entry.grace_task
                except asyncio.CancelledError:
                    pass
            entry.grace_task = None

            entry.state = SessionState.FINALIZING

        logger.info("[REGISTRY] Explicit finalize for %s", conversation_id)
        await self._run_finalize(entry)

    async def _run_finalize(self, entry: SessionEntry) -> None:
        """Invoke the injected finalize callback and drop the entry from the map."""
        try:
            await entry.finalize_cb()
        except Exception:
            logger.exception(
                "[REGISTRY] finalize_cb failed for %s",
                entry.conversation_id,
            )

        await self._remove(entry.conversation_id)

        async with entry.lock:
            entry.state = SessionState.FINALIZED

        logger.info(
            "[REGISTRY] Finalized %s (remaining=%d)",
            entry.conversation_id,
            len(self._entries),
        )

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    async def shutdown_all(self) -> None:
        """Finalize every tracked session. Called on process shutdown.

        We finalize (rather than drop) so any in-flight workout state is
        still persisted and post-processing still runs. Otherwise users
        would lose their workouts on every deploy.
        """
        async with self._map_lock:
            conv_ids = list(self._entries.keys())

        logger.info("[REGISTRY] Shutdown: finalizing %d sessions", len(conv_ids))
        for conv_id in conv_ids:
            try:
                await self.finalize_explicit(conv_id)
            except Exception:
                logger.exception(
                    "[REGISTRY] Shutdown finalize failed for %s",
                    conv_id,
                )

    # ------------------------------------------------------------------
    # Introspection (debugging / health checks)
    # ------------------------------------------------------------------

    async def snapshot(self) -> list[dict[str, Any]]:
        """Return a lightweight summary of every tracked session."""
        async with self._map_lock:
            entries = list(self._entries.values())

        now = datetime.now(timezone.utc)
        return [
            {
                "conversation_id": e.conversation_id,
                "user_id": e.user_id,
                "state": e.state.value,
                "age_seconds": (now - e.registered_at).total_seconds(),
                "disconnect_age_seconds": (
                    (now - e.disconnect_at).total_seconds()
                    if e.disconnect_at is not None
                    else None
                ),
                "resume_count": e.resume_count,
            }
            for e in entries
        ]


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_registry: Optional[SessionRegistry] = None


def get_registry() -> SessionRegistry:
    """Return the process-wide session registry."""
    global _registry
    if _registry is None:
        _registry = SessionRegistry()
    return _registry
