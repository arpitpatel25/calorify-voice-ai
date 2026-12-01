"""Session-start helper that consults the precomputed cache.

``get_or_compute_context`` is called from ``session_factory.build_session``
in place of the direct ``build_pre_conversation_context`` call. It handles
six cases, trading off latency against staleness to deliver a ready
``PreConversationContext`` as fast as possible without ever returning
bad data.

    1. No stored state              -> compute inline, store READY
    2. READY + fresh                -> return cached (hot path, <100ms)
    3. READY + stale                -> trigger async recompute, compute inline
    4. PENDING (worker not yet)     -> brief wait then compute inline
    5. IN_PROGRESS                  -> poll up to MAX_POLL_SECONDS
    6. FAILED                       -> compute inline
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Optional

from pymongo.database import Database

from calorify.app.check_in_context.orchestrator import (
    CheckInContextOrchestrator,
    is_fresh,
)
from calorify.app.check_in_context.repository import CheckInContextRepository
from calorify.app.check_in_context.schema import CheckInContextStatus
from calorify.voice.pre_conversation_context import build_pre_conversation_context
from calorify.voice.pre_conversation_schema import PreConversationContext

logger = logging.getLogger(__name__)


# Upper bound on how long we'll block a session start waiting for the
# worker to finish an IN_PROGRESS compute. After this, we give up and
# compute inline.
MAX_POLL_SECONDS = 15.0
POLL_INTERVAL_SECONDS = 0.5

# How long to wait for a PENDING job to progress to IN_PROGRESS before
# assuming the worker is slow and going inline.
PENDING_GRACE_SECONDS = 1.0


async def get_or_compute_context(
    user_id: str,
    mode: str,
    db: Database,
) -> PreConversationContext:
    """Return a ``PreConversationContext`` for this session.

    Reads from the precomputed cache when possible, falls back to inline
    compute when the cache is missing, stale, or cannot be produced in
    time. Never returns ``None``.
    """
    repo = CheckInContextRepository(db)
    state = repo.get(user_id)
    now = datetime.now(timezone.utc)

    # Case 1 — no stored state (cold start or brand-new user)
    if state is None:
        logger.info("[CHECK-IN-CTX] %s: no state — inline compute", user_id)
        return await _compute_inline(user_id, mode, db, repo)

    # Case 2 — cache hit
    if state.status == CheckInContextStatus.READY and is_fresh(state, now):
        age = None if state.ready_at is None else now - state.ready_at
        logger.info("[CHECK-IN-CTX] %s: cache hit (age=%s)", user_id, age)
        return _deserialize(state.context)

    # Case 3 — cached but stale
    if state.status == CheckInContextStatus.READY:
        logger.info(
            "[CHECK-IN-CTX] %s: cached but stale — async recompute + inline",
            user_id,
        )
        # Fire-and-forget async recompute so the next session is hot
        CheckInContextOrchestrator(repo=repo).request_recompute(
            user_id, reason="stale_at_session_start",
        )
        return await _compute_inline(user_id, mode, db, repo)

    # Case 4 — pending (worker hasn't started yet)
    if state.status == CheckInContextStatus.PENDING:
        logger.info(
            "[CHECK-IN-CTX] %s: pending — short grace then fallback",
            user_id,
        )
        await asyncio.sleep(PENDING_GRACE_SECONDS)
        state = repo.get(user_id)
        if state is not None and state.status == CheckInContextStatus.READY:
            return _deserialize(state.context)
        if state is not None and state.status == CheckInContextStatus.IN_PROGRESS:
            return await _poll_in_progress(user_id, mode, db, repo)
        return await _compute_inline(user_id, mode, db, repo)

    # Case 5 — worker is currently computing
    if state.status == CheckInContextStatus.IN_PROGRESS:
        return await _poll_in_progress(user_id, mode, db, repo)

    # Case 6 — previous compute failed
    logger.info("[CHECK-IN-CTX] %s: previous compute failed — inline retry", user_id)
    return await _compute_inline(user_id, mode, db, repo)


# ----------------------------------------------------------------------
# Internal helpers
# ----------------------------------------------------------------------


async def _poll_in_progress(
    user_id: str,
    mode: str,
    db: Database,
    repo: CheckInContextRepository,
) -> PreConversationContext:
    """Block briefly while the worker finishes, then fall back to inline."""
    deadline = time.monotonic() + MAX_POLL_SECONDS
    logger.info(
        "[CHECK-IN-CTX] %s: polling in-progress worker (max=%.1fs)",
        user_id, MAX_POLL_SECONDS,
    )
    while time.monotonic() < deadline:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        state = repo.get(user_id)
        if state is None:
            break
        if state.status == CheckInContextStatus.READY:
            logger.info("[CHECK-IN-CTX] %s: worker finished during poll", user_id)
            return _deserialize(state.context)
        if state.status == CheckInContextStatus.FAILED:
            logger.warning("[CHECK-IN-CTX] %s: worker reported failure", user_id)
            break
    logger.warning(
        "[CHECK-IN-CTX] %s: poll exhausted — inline fallback", user_id,
    )
    return await _compute_inline(user_id, mode, db, repo)


async def _compute_inline(
    user_id: str,
    mode: str,
    db: Database,
    repo: CheckInContextRepository,
) -> PreConversationContext:
    """Run ``build_pre_conversation_context`` synchronously in a worker thread.

    Stores the result as READY so the next session reads from cache.
    """
    ctx: PreConversationContext = await asyncio.to_thread(
        build_pre_conversation_context, user_id, mode, db,
    )
    try:
        repo.set_ready(user_id, ctx.model_dump(mode="json"))
    except Exception:
        # Storing the inline-computed result is a nice-to-have, not
        # required for the session to proceed.
        logger.exception(
            "[CHECK-IN-CTX] %s: failed to store inline-computed context",
            user_id,
        )
    return ctx


def _deserialize(raw: Optional[dict]) -> PreConversationContext:
    if not raw:
        raise ValueError("Stored context is empty — cannot deserialize")
    return PreConversationContext.model_validate(raw)
