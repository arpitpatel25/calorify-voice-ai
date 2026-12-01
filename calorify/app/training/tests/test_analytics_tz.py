"""Regression: training analytics must survive mixed tz-aware / tz-naive
``event_date`` values in the TrainingEvent collection.

The bug: ``get_training_analytics`` used ``datetime.utcnow()`` (naive)
for ``period_cutoff`` while ``muscle_group_balance`` used
``datetime.now(timezone.utc)`` (aware). For users whose events came
back from Mongo as tz-aware, the analytics route 500'd with
``TypeError: can't compare offset-naive and offset-aware datetimes``.

Fix: ``_fetch_training_events`` normalises every event_date to aware
UTC once, and the route uses an aware cutoff. These tests cover both
the helper (direct) and the downstream comparison logic.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from calorify.app.training.routes import _fetch_training_events


def _ev(event_date: datetime, user_id: str = "u1") -> dict:
    """Minimal TrainingEvent doc — only fields touched by the tz path."""
    return {
        "user_id": user_id,
        "event_date": event_date,
        "deleted": False,
        "strength_data": {"exercises": []},
    }


@pytest.fixture
def db():
    return mongomock.MongoClient().db


class TestFetchTrainingEventsNormalisation:
    """Every event returned must have tz-aware event_date — regardless of
    how it was written. This is the single source of truth for the
    rest of the analytics pipeline."""

    def test_naive_events_become_aware(self, db):
        now_naive = datetime(2026, 5, 20, 12, 0, 0)
        db["TrainingEvent"].insert_one(_ev(now_naive))
        events = _fetch_training_events(db, "u1", period_days=28)
        assert len(events) == 1
        assert events[0]["event_date"].tzinfo is timezone.utc

    def test_aware_events_pass_through_unchanged(self, db):
        now_aware = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc)
        db["TrainingEvent"].insert_one(_ev(now_aware))
        events = _fetch_training_events(db, "u1", period_days=28)
        assert len(events) == 1
        assert events[0]["event_date"] == now_aware

    def test_mixed_naive_and_aware_all_become_aware(self, db):
        # This is the exact production state that triggered the 500.
        naive = datetime(2026, 5, 20, 12, 0, 0)
        aware = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
        db["TrainingEvent"].insert_many([_ev(naive), _ev(aware)])
        events = _fetch_training_events(db, "u1", period_days=28)
        assert len(events) == 2
        for ev in events:
            assert ev["event_date"].tzinfo is not None

    def test_cutoff_filter_works_with_normalised_events(self, db):
        # Bug scenario: comparing an aware cutoff against a naive event
        # raises. After normalisation the comparison must succeed and
        # return the expected slice.
        now = datetime.now(timezone.utc)
        recent_naive = (now - timedelta(days=5)).replace(tzinfo=None)
        old_aware = now - timedelta(days=40)
        db["TrainingEvent"].insert_many([_ev(recent_naive), _ev(old_aware)])

        events = _fetch_training_events(db, "u1", period_days=28)
        # Period cutoff is 28d back. Both events fall inside the 2× buffer
        # (56d) the fetch helper uses, so both come back.
        assert len(events) == 2

        period_cutoff = datetime.now(timezone.utc) - timedelta(days=28)
        in_period = [ev for ev in events if ev["event_date"] >= period_cutoff]
        assert len(in_period) == 1
        assert in_period[0]["event_date"].tzinfo is timezone.utc

    def test_event_with_no_event_date_field_does_not_crash(self, db):
        # Defensive: malformed event shouldn't break the helper.
        db["TrainingEvent"].insert_one({
            "user_id": "u1", "deleted": False, "strength_data": {},
        })
        events = _fetch_training_events(db, "u1", period_days=28)
        # The query has $gte on event_date so missing-field docs are
        # filtered out by Mongo. Confirm we still don't crash if one slips
        # through (e.g. event_date stored as None).
        assert isinstance(events, list)


class TestMuscleGroupBalanceTzMix:
    """Direct test of the downstream helper that originally crashed."""

    def test_muscle_group_balance_handles_aware_events(self):
        from calorify.api.utils.analytics_helpers import muscle_group_balance

        now = datetime.now(timezone.utc)
        # Events spanning current + previous period, all aware (as they
        # are after _fetch_training_events normalises them).
        events = [
            {
                "event_date": now - timedelta(days=3),
                "strength_data": {"exercises": [
                    {"exercise_name": "Bench Press",
                     "sets": [{"weight_kg": 60, "reps": 5}] * 3},
                ]},
            },
        ]
        all_events = events + [
            {
                "event_date": now - timedelta(days=40),
                "strength_data": {"exercises": [
                    {"exercise_name": "Squat",
                     "sets": [{"weight_kg": 80, "reps": 5}] * 3},
                ]},
            },
        ]
        # Before the fix this raised TypeError on the cutoff comparison
        # when events were naive. Now both sides are aware → clean run.
        result = muscle_group_balance(events, 28, all_events)
        assert "current_period" in result
        assert "previous_period" in result
