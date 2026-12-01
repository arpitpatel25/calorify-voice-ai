"""Orchestrator for triggering async pre-conversation context recomputes.

This is the single entry point any caller (login, post-conversation,
onboarding completion) uses to ask for a refreshed context. The class
handles:

    - Deduplication: skip if a recent recompute is already ready + fresh.
    - In-flight suppression: skip if one is currently pending/in_progress
      and the lock is not stale.
    - Stale-lock recovery: re-enqueue if a worker died mid-compute and
      the lock is older than STALE_LOCK_THRESHOLD.
    - Freshness check: a READY context is considered fresh while within
      FRESHNESS_MAX_AGE AND the same time-of-day window (so morning vs
      evening question framing stays relevant).

Callers do not interact with SQS, Mongo, or state machines directly —
they just call ``request_recompute(user_id, reason)``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from calorify.app.check_in_context.repository import CheckInContextRepository
from calorify.app.check_in_context.schema import (
    CheckInContextState,
    CheckInContextStatus,
)
from calorify.core.config import settings
from calorify.core.database import get_db
from calorify.core.queue import SQSClient

logger = logging.getLogger(__name__)


def _freshness_max_age() -> timedelta:
    """Runtime lookup of the freshness window from settings.

    Sourced from ``VOICE_CHECK_IN_CONTEXT_FRESHNESS_MINUTES`` so it can
    be tuned via env / GitHub secret without a code change. Read per
    call so tests (and hypothetical live reloads) see the current value.
    """
    return timedelta(minutes=settings.VOICE_CHECK_IN_CONTEXT_FRESHNESS_MINUTES)


# Kept for callers that want the value directly (e.g. tests). Evaluated
# at import time with the default; prefer ``_freshness_max_age()`` inside
# the module for dynamic reads.
FRESHNESS_MAX_AGE = _freshness_max_age()

# A PENDING/IN_PROGRESS lock older than this is presumed abandoned
# (worker crashed, SQS message expired, etc.) and gets re-enqueued.
STALE_LOCK_THRESHOLD = timedelta(minutes=2)

# Time-of-day proximity window for freshness, in hours. A context computed
# at hour H is considered "in the same framing window" as a read at hour
# H+/-TIME_OF_DAY_HOURS. Previously we used four hard buckets
# (0-6 / 6-12 / 12-18 / 18-24), which made a 17:55 compute look stale at
# 18:01 even though both are clearly "evening". The sliding window keeps
# the same intent (morning-vs-evening framing stays relevant) without the
# bucket-boundary cliff.
_TIME_OF_DAY_HOURS = 2


# Job type used on the SQS event queue — must match the worker branch.
JOB_TYPE_RECOMPUTE = "recompute_check_in_context"


def _hour_distance(a: datetime, b: datetime) -> int:
    """Shortest circular distance between two times' hour-of-day, in hours.

    Treats 23:00 and 01:00 as 2 hours apart, not 22. Both inputs are
    expected to be timezone-aware (the orchestrator only ever passes UTC).
    """
    diff = abs(a.hour - b.hour)
    return min(diff, 24 - diff)


def is_fresh(
    state: CheckInContextState,
    now: Optional[datetime] = None,
) -> bool:
    """A READY state is fresh if ready_at is recent and within the
    time-of-day proximity window.
    """
    if state.status != CheckInContextStatus.READY or state.ready_at is None:
        return False
    now = now or datetime.now(timezone.utc)
    if now - state.ready_at > _freshness_max_age():
        return False
    return _hour_distance(state.ready_at, now) <= _TIME_OF_DAY_HOURS


class CheckInContextOrchestrator:
    """Triggers async recomputes of per-user pre-conversation context."""

    def __init__(
        self,
        repo: Optional[CheckInContextRepository] = None,
        sqs_client: Optional[SQSClient] = None,
    ) -> None:
        self._repo = repo or CheckInContextRepository(get_db())
        self._sqs = sqs_client or SQSClient()

    def request_recompute(self, user_id: str, reason: str = "manual") -> str:
        """Request an async recompute for this user.

        Safe to call on every login / event — duplicate calls are collapsed.

        Returns one of:
            ``"fresh"``      — existing READY state is within the freshness window
            ``"in_flight"``  — a compute is already PENDING/IN_PROGRESS
            ``"enqueued"``   — a new SQS message was sent
            ``"error"``      — failed to enqueue (SQS down); context stays stale
        """
        now = datetime.now(timezone.utc)
        state = self._repo.get(user_id)

        if state and is_fresh(state, now):
            logger.debug(
                "[CHECK-IN-CTX] %s already fresh (reason=%s)", user_id, reason,
            )
            return "fresh"

        if state and state.status in (
            CheckInContextStatus.PENDING,
            CheckInContextStatus.IN_PROGRESS,
        ):
            lock_ts = state.started_at or state.enqueued_at
            if lock_ts is not None and (now - lock_ts) < STALE_LOCK_THRESHOLD:
                logger.debug(
                    "[CHECK-IN-CTX] %s already in flight (status=%s)",
                    user_id, state.status.value,
                )
                return "in_flight"
            logger.warning(
                "[CHECK-IN-CTX] Stale lock for %s (status=%s, age=%s) — re-enqueuing",
                user_id, state.status.value,
                None if lock_ts is None else (now - lock_ts),
            )

        try:
            self._repo.set_pending(user_id, reason=reason)
            self._sqs.send_event_job(
                user_id,
                {
                    "job_type": JOB_TYPE_RECOMPUTE,
                    "user_id": user_id,
                    "reason": reason,
                },
            )
            logger.info(
                "[CHECK-IN-CTX] Enqueued recompute for %s (reason=%s)",
                user_id, reason,
            )
            return "enqueued"
        except Exception:
            logger.exception(
                "[CHECK-IN-CTX] Failed to enqueue recompute for %s (reason=%s)",
                user_id, reason,
            )
            return "error"
