"""Unit tests for freshness logic + orchestrator dedup/enqueue decisions.

No MongoDB — the repository and SQS client are mocked so these tests
cover pure control-flow: cache hits, stale locks, in-flight suppression.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from calorify.app.check_in_context.orchestrator import (
    FRESHNESS_MAX_AGE,
    STALE_LOCK_THRESHOLD,
    CheckInContextOrchestrator,
    is_fresh,
)
from calorify.app.check_in_context.schema import (
    CheckInContextState,
    CheckInContextStatus,
)


def _state(
    *,
    status: CheckInContextStatus,
    ready_at: datetime | None = None,
    enqueued_at: datetime | None = None,
    started_at: datetime | None = None,
) -> CheckInContextState:
    return CheckInContextState(
        user_id="u1",
        status=status,
        ready_at=ready_at,
        enqueued_at=enqueued_at,
        started_at=started_at,
    )


# ----------------------------------------------------------------------
# is_fresh
# ----------------------------------------------------------------------


class TestIsFresh:
    def test_non_ready_is_never_fresh(self):
        now = datetime(2026, 4, 19, 10, 0, tzinfo=timezone.utc)
        for status in (
            CheckInContextStatus.PENDING,
            CheckInContextStatus.IN_PROGRESS,
            CheckInContextStatus.FAILED,
        ):
            assert not is_fresh(_state(status=status), now)

    def test_ready_without_ready_at_is_not_fresh(self):
        now = datetime(2026, 4, 19, 10, 0, tzinfo=timezone.utc)
        assert not is_fresh(_state(status=CheckInContextStatus.READY), now)

    def test_ready_just_now_is_fresh(self):
        now = datetime(2026, 4, 19, 10, 0, tzinfo=timezone.utc)
        state = _state(status=CheckInContextStatus.READY, ready_at=now)
        assert is_fresh(state, now)

    def test_ready_within_freshness_window_same_bucket_is_fresh(self):
        now = datetime(2026, 4, 19, 10, 0, tzinfo=timezone.utc)
        ready = now - timedelta(minutes=30)
        assert is_fresh(
            _state(status=CheckInContextStatus.READY, ready_at=ready), now,
        )

    def test_ready_past_freshness_max_age_is_stale(self):
        now = datetime(2026, 4, 19, 10, 0, tzinfo=timezone.utc)
        ready = now - FRESHNESS_MAX_AGE - timedelta(minutes=1)
        assert not is_fresh(
            _state(status=CheckInContextStatus.READY, ready_at=ready), now,
        )

    def test_ready_within_time_of_day_window_is_fresh(self):
        # Old behaviour (bucket model) would treat 11:30 → 12:30 as a
        # bucket crossing and mark stale. The sliding window (±2h) keeps
        # the same intent (morning vs evening framing stays valid) while
        # removing the cliff edge at the hour boundary.
        ready = datetime(2026, 4, 19, 11, 30, tzinfo=timezone.utc)
        now = datetime(2026, 4, 19, 12, 30, tzinfo=timezone.utc)
        assert is_fresh(
            _state(status=CheckInContextStatus.READY, ready_at=ready), now,
        )

    def test_ready_far_outside_time_of_day_window_is_stale(self):
        # 4 hours of clock-hour drift is outside the ±2h window even when
        # well within the freshness max age.
        ready = datetime(2026, 4, 19, 8, 0, tzinfo=timezone.utc)
        now = datetime(2026, 4, 19, 12, 30, tzinfo=timezone.utc)
        assert not is_fresh(
            _state(status=CheckInContextStatus.READY, ready_at=ready), now,
        )

    def test_ready_across_midnight_uses_circular_distance(self):
        # 23:00 and 01:00 are 2 hours apart on the circular clock, not 22.
        # The window is inclusive at the boundary.
        ready = datetime(2026, 4, 19, 23, 0, tzinfo=timezone.utc)
        now = datetime(2026, 4, 20, 1, 0, tzinfo=timezone.utc)
        assert is_fresh(
            _state(status=CheckInContextStatus.READY, ready_at=ready), now,
        )


# ----------------------------------------------------------------------
# Orchestrator.request_recompute — behaviour
# ----------------------------------------------------------------------


class TestOrchestratorRequestRecompute:
    def _make_orch(self, state: CheckInContextState | None):
        repo = MagicMock()
        repo.get.return_value = state
        sqs = MagicMock()
        return CheckInContextOrchestrator(repo=repo, sqs_client=sqs), repo, sqs

    def test_no_state_enqueues(self):
        orch, repo, sqs = self._make_orch(None)
        result = orch.request_recompute("u1", reason="login")
        assert result == "enqueued"
        repo.set_pending.assert_called_once_with("u1", reason="login")
        sqs.send_event_job.assert_called_once()

    def test_fresh_state_is_no_op(self):
        now = datetime.now(timezone.utc)
        state = _state(status=CheckInContextStatus.READY, ready_at=now)
        orch, repo, sqs = self._make_orch(state)
        result = orch.request_recompute("u1", reason="login")
        assert result == "fresh"
        repo.set_pending.assert_not_called()
        sqs.send_event_job.assert_not_called()

    def test_stale_ready_state_enqueues(self):
        # ready_at older than FRESHNESS_MAX_AGE
        ready = datetime.now(timezone.utc) - FRESHNESS_MAX_AGE - timedelta(minutes=1)
        state = _state(status=CheckInContextStatus.READY, ready_at=ready)
        orch, repo, sqs = self._make_orch(state)
        result = orch.request_recompute("u1", reason="login")
        assert result == "enqueued"
        repo.set_pending.assert_called_once()
        sqs.send_event_job.assert_called_once()

    def test_pending_within_lock_threshold_is_in_flight(self):
        enqueued_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        state = _state(
            status=CheckInContextStatus.PENDING, enqueued_at=enqueued_at,
        )
        orch, repo, sqs = self._make_orch(state)
        result = orch.request_recompute("u1", reason="login")
        assert result == "in_flight"
        repo.set_pending.assert_not_called()
        sqs.send_event_job.assert_not_called()

    def test_in_progress_within_lock_threshold_is_in_flight(self):
        started_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        state = _state(
            status=CheckInContextStatus.IN_PROGRESS, started_at=started_at,
        )
        orch, repo, sqs = self._make_orch(state)
        assert orch.request_recompute("u1", reason="login") == "in_flight"

    def test_stale_pending_lock_reenqueues(self):
        enqueued_at = datetime.now(timezone.utc) - STALE_LOCK_THRESHOLD - timedelta(seconds=30)
        state = _state(
            status=CheckInContextStatus.PENDING, enqueued_at=enqueued_at,
        )
        orch, repo, sqs = self._make_orch(state)
        result = orch.request_recompute("u1", reason="login")
        assert result == "enqueued"
        repo.set_pending.assert_called_once()
        sqs.send_event_job.assert_called_once()

    def test_failed_state_enqueues(self):
        state = _state(status=CheckInContextStatus.FAILED)
        orch, repo, sqs = self._make_orch(state)
        assert orch.request_recompute("u1", reason="retry") == "enqueued"

    def test_sqs_failure_returns_error(self):
        orch, repo, sqs = self._make_orch(None)
        sqs.send_event_job.side_effect = RuntimeError("boom")
        assert orch.request_recompute("u1", reason="login") == "error"
