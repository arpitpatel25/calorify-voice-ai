"""
Thorough tests for all 10 workout tools.

Tests cover: happy path, edge cases, error conditions, state mutations,
and realistic multi-step workout scenarios.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from calorify.app.conversation.schema import (
    ConversationMode,
    LiveEntry,
    LiveExercise,
    TimerState,
    TimestampedNote,
    WorkoutPhase,
    WorkoutState,
)
from calorify.voice.tools.executor import ToolExecutor


@pytest.fixture
def db():
    return MagicMock()


@pytest.fixture
def ws():
    return WorkoutState(phase=WorkoutPhase.AMBIENT)


@pytest.fixture
def executor(db, ws):
    return ToolExecutor(
        db=db, user_id="user1",
        mode=ConversationMode.WORKOUT,
        phase=WorkoutPhase.AMBIENT,
        workout_state=ws,
    )


# =================================================================
# log_exercise_start
# =================================================================


class TestLogExerciseStart:
    def test_basic(self, executor, ws):
        r = executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        assert r["exercise"] == "Bench Press"
        assert r["exercise_number"] == 1
        assert ws.current_exercise == "Bench Press"
        assert ws.total_exercises == 1
        assert len(ws.exercises) == 1

    def test_multiple_exercises(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        executor.execute("log_exercise_start", {"exercise": "Deadlift"})
        assert ws.total_exercises == 3
        assert ws.current_exercise == "Deadlift"
        assert [ex.name for ex in ws.exercises] == ["Bench Press", "Squats", "Deadlift"]

    def test_missing_exercise_name(self, executor):
        r = executor.execute("log_exercise_start", {})
        assert r["is_error"] is True

    def test_empty_exercise_name(self, executor):
        r = executor.execute("log_exercise_start", {"exercise": ""})
        assert r["is_error"] is True

    def test_exercise_has_timestamp(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Test"})
        assert ws.exercises[0].started_at is not None

    def test_no_workout_state(self, db):
        """Tools should handle missing workout_state gracefully."""
        executor = ToolExecutor(
            db=db, user_id="user1",
            mode=ConversationMode.WORKOUT,
            phase=WorkoutPhase.AMBIENT,
            workout_state=None,
        )
        r = executor.execute("log_exercise_start", {"exercise": "Test"})
        assert r["is_error"] is True


# =================================================================
# log_entry
# =================================================================


class TestLogEntry:
    def test_basic_with_current_exercise(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        r = executor.execute("log_entry", {"detail": "10 reps at 60kg"})
        assert r["logged"] is True
        assert r["exercise"] == "Bench Press"
        assert r["entry_number"] == 1
        assert ws.total_entries == 1
        assert ws.exercises[0].entries[0].detail == "10 reps at 60kg"

    def test_auto_increment_count(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        executor.execute("log_entry", {"detail": "10 reps"})
        executor.execute("log_entry", {"detail": "8 reps"})
        executor.execute("log_entry", {"detail": "6 reps"})
        entries = ws.exercises[0].entries
        assert [e.count for e in entries] == [1, 2, 3]
        assert ws.total_entries == 3

    def test_with_rpe(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        executor.execute("log_entry", {"detail": "5 reps at 100kg", "rpe": 8})
        assert ws.exercises[0].entries[0].rpe == 8

    def test_without_rpe(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        executor.execute("log_entry", {"detail": "5 reps at 100kg"})
        assert ws.exercises[0].entries[0].rpe is None

    def test_bulk_log(self, executor, ws):
        """User says '3 sets of 10 at 60kg'."""
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        r = executor.execute("log_entry", {"detail": "10 reps at 60kg", "count": 3})
        assert r["entries_added"] == 3
        assert ws.total_entries == 3
        assert len(ws.exercises[0].entries) == 3
        assert [e.count for e in ws.exercises[0].entries] == [1, 2, 3]

    def test_no_current_exercise_auto_creates(self, executor, ws):
        """If user logs an entry with exercise name but no exercise started."""
        r = executor.execute("log_entry", {"exercise": "Pull-ups", "detail": "10 reps"})
        assert r["logged"] is True
        assert ws.total_exercises == 1
        assert ws.exercises[0].name == "Pull-ups"
        assert ws.current_exercise == "Pull-ups"

    def test_no_exercise_no_name_fails(self, executor, ws):
        """No current exercise and no exercise param — should fail."""
        r = executor.execute("log_entry", {"detail": "10 reps"})
        assert r["is_error"] is True

    def test_missing_detail(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Test"})
        r = executor.execute("log_entry", {})
        assert r["is_error"] is True

    def test_empty_detail(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Test"})
        r = executor.execute("log_entry", {"detail": ""})
        assert r["is_error"] is True

    def test_entry_has_timestamp(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Test"})
        executor.execute("log_entry", {"detail": "something"})
        assert ws.exercises[0].entries[0].timestamp is not None

    def test_entries_across_exercises(self, executor, ws):
        """Entries should go to the correct exercise."""
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "set 1"})
        executor.execute("log_entry", {"detail": "set 2"})
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        executor.execute("log_entry", {"detail": "set 1"})
        assert len(ws.exercises[0].entries) == 2  # Bench
        assert len(ws.exercises[1].entries) == 1  # Squats
        assert ws.total_entries == 3

    def test_log_to_specific_exercise(self, executor, ws):
        """Log entry to a specific exercise by name (not current)."""
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "set 1"})
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        # Log back to Bench explicitly
        executor.execute("log_entry", {"exercise": "Bench", "detail": "set 2"})
        assert len(ws.exercises[0].entries) == 2  # Bench now has 2
        assert len(ws.exercises[1].entries) == 0  # Squats has 0

    def test_swimming_entry(self, executor, ws):
        """Non-strength entry — swimming."""
        executor.execute("log_exercise_start", {"exercise": "Butterfly"})
        r = executor.execute("log_entry", {"detail": "400m in 3:20"})
        assert r["logged"] is True
        assert ws.exercises[0].entries[0].detail == "400m in 3:20"

    def test_running_entry(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Tempo Run"})
        r = executor.execute("log_entry", {"detail": "3 miles at 7:30 pace"})
        assert r["logged"] is True

    def test_drill_entry(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Ladder Drill"})
        r = executor.execute("log_entry", {"detail": "5 minutes"})
        assert r["logged"] is True


# =================================================================
# correct_entry
# =================================================================


class TestCorrectEntry:
    def test_correct_detail(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "10 reps at 50kg"})
        r = executor.execute("correct_entry", {"field": "detail", "value": "10 reps at 60kg"})
        assert r["corrected"] is True
        assert r["old_value"] == "10 reps at 50kg"
        assert r["new_value"] == "10 reps at 60kg"
        assert ws.exercises[0].entries[0].detail == "10 reps at 60kg"

    def test_correct_rpe(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "10 reps", "rpe": 6})
        r = executor.execute("correct_entry", {"field": "rpe", "value": "8"})
        assert r["corrected"] is True
        assert ws.exercises[0].entries[0].rpe == 8

    def test_correct_rpe_invalid(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "10 reps"})
        r = executor.execute("correct_entry", {"field": "rpe", "value": "not a number"})
        assert r["is_error"] is True

    def test_correct_exercise_name(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Flat Bench"})
        r = executor.execute("correct_entry", {"field": "exercise_name", "value": "Incline Bench"})
        assert r["corrected"] is True
        assert ws.exercises[0].name == "Incline Bench"
        assert ws.current_exercise == "Incline Bench"

    def test_correct_with_no_entries(self, executor, ws):
        r = executor.execute("correct_entry", {"field": "detail", "value": "test"})
        assert r["is_error"] is True

    def test_correct_with_no_exercises(self, executor, ws):
        r = executor.execute("correct_entry", {"field": "exercise_name", "value": "test"})
        assert r["is_error"] is True

    def test_corrects_most_recent_entry(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "set 1"})
        executor.execute("log_entry", {"detail": "set 2"})
        executor.execute("log_entry", {"detail": "set 3"})
        executor.execute("correct_entry", {"field": "detail", "value": "set 3 corrected"})
        assert ws.exercises[0].entries[2].detail == "set 3 corrected"
        assert ws.exercises[0].entries[0].detail == "set 1"  # unchanged
        assert ws.exercises[0].entries[1].detail == "set 2"  # unchanged

    def test_unknown_field(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "test"})
        r = executor.execute("correct_entry", {"field": "weight_kg", "value": "100"})
        assert r["is_error"] is True

    def test_missing_params(self, executor, ws):
        r = executor.execute("correct_entry", {})
        assert r["is_error"] is True

    def test_correct_across_exercises(self, executor, ws):
        """Corrects most recent entry across all exercises (last exercise)."""
        executor.execute("log_exercise_start", {"exercise": "Bench"})
        executor.execute("log_entry", {"detail": "bench set"})
        executor.execute("log_exercise_start", {"exercise": "Squats"})
        executor.execute("log_entry", {"detail": "squat set wrong"})
        executor.execute("correct_entry", {"field": "detail", "value": "squat set correct"})
        assert ws.exercises[1].entries[0].detail == "squat set correct"
        assert ws.exercises[0].entries[0].detail == "bench set"  # unchanged


# =================================================================
# start_timer
# =================================================================


class TestStartTimer:
    def test_basic(self, executor, ws):
        r = executor.execute("start_timer", {"seconds": 120})
        assert r["started"] is True
        assert r["seconds"] == 120
        assert ws.active_timer is not None
        assert ws.active_timer.seconds == 120
        assert ws.active_timer.warning_sent is False

    def test_replaces_existing_timer(self, executor, ws):
        executor.execute("start_timer", {"seconds": 120})
        executor.execute("start_timer", {"seconds": 90})
        assert ws.active_timer.seconds == 90

    def test_max_timer_capped(self, executor, ws):
        r = executor.execute("start_timer", {"seconds": 9999})
        assert r["seconds"] == 600  # Max 10 minutes

    def test_zero_seconds(self, executor, ws):
        r = executor.execute("start_timer", {"seconds": 0})
        assert r["is_error"] is True

    def test_negative_seconds(self, executor, ws):
        r = executor.execute("start_timer", {"seconds": -10})
        assert r["is_error"] is True

    def test_missing_seconds(self, executor, ws):
        r = executor.execute("start_timer", {})
        assert r["is_error"] is True

    def test_timer_has_timestamp(self, executor, ws):
        executor.execute("start_timer", {"seconds": 60})
        assert ws.active_timer.started_at is not None

# =================================================================
# recall_session
# =================================================================


class TestRecallSession:
    def test_empty_session(self, executor, ws):
        r = executor.execute("recall_session", {})
        assert "0 exercises" in r["summary"]
        assert r["total_exercises"] == 0
        assert r["total_entries"] == 0

    def test_with_exercises(self, executor, ws):
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        executor.execute("log_entry", {"detail": "10 reps at 60kg", "rpe": 7})
        executor.execute("log_entry", {"detail": "8 reps at 60kg"})
        executor.execute("log_exercise_start", {"exercise": "Incline"})
        executor.execute("log_entry", {"detail": "12 reps at 20kg"})
        r = executor.execute("recall_session", {})
        assert r["total_exercises"] == 2
        assert r["total_entries"] == 3
        assert "Bench Press" in r["summary"]
        assert "Incline" in r["summary"]
        assert "RPE 7" in r["summary"]

    def test_with_plan(self, executor, ws):
        executor.execute("store_plan", {"plan_text": "chest day, 4 exercises"})
        r = executor.execute("recall_session", {"include_plan": True})
        assert "chest day" in r["summary"]

    def test_without_plan_flag(self, executor, ws):
        executor.execute("store_plan", {"plan_text": "chest day"})
        r = executor.execute("recall_session", {})
        assert "chest day" not in r["summary"]


# =================================================================
# store_plan
# =================================================================


class TestStorePlan:
    def test_basic(self, executor, ws):
        r = executor.execute("store_plan", {"plan_text": "Chest and triceps"})
        assert r["stored"] is True
        assert len(ws.plans) == 1
        assert ws.plans[0].text == "Chest and triceps"

    def test_multiple_plans_appended(self, executor, ws):
        executor.execute("store_plan", {"plan_text": "Plan A"})
        executor.execute("store_plan", {"plan_text": "Plan B — adding shoulders"})
        assert len(ws.plans) == 2
        assert ws.plans[0].text == "Plan A"
        assert ws.plans[1].text == "Plan B — adding shoulders"

    def test_empty_plan(self, executor, ws):
        r = executor.execute("store_plan", {"plan_text": ""})
        assert r["is_error"] is True

    def test_missing_plan(self, executor, ws):
        r = executor.execute("store_plan", {})
        assert r["is_error"] is True

    def test_plan_has_timestamp(self, executor, ws):
        executor.execute("store_plan", {"plan_text": "test"})
        assert ws.plans[0].timestamp is not None


# =================================================================
# Realistic multi-step workout scenario
# =================================================================


class TestFullWorkoutScenario:
    """Simulates a realistic chest workout from start to finish."""

    def test_full_chest_workout(self, executor, ws):
        # User states plan
        executor.execute("store_plan", {"plan_text": "Chest and triceps, 4 exercises, 4 sets each"})

        # Exercise 1: Bench Press
        executor.execute("log_exercise_start", {"exercise": "Bench Press"})
        executor.execute("log_entry", {"detail": "10 reps at 60kg"})
        executor.execute("start_timer", {"seconds": 90})
        executor.execute("log_entry", {"detail": "8 reps at 60kg", "rpe": 7})
        # User corrects: "actually that was 65kg"
        executor.execute("correct_entry", {"field": "detail", "value": "8 reps at 65kg"})
        executor.execute("start_timer", {"seconds": 120})
        executor.execute("log_entry", {"detail": "6 reps at 65kg", "rpe": 8})

        # Exercise 2: Incline DB Press
        executor.execute("log_exercise_start", {"exercise": "Incline DB Press"})
        executor.execute("log_entry", {"detail": "12 reps at 22kg"})
        executor.execute("log_entry", {"detail": "10 reps at 22kg"})
        executor.execute("log_entry", {"detail": "8 reps at 22kg", "rpe": 8})

        # User asks for progress
        r = executor.execute("recall_session", {"include_plan": True})

        # Verify final state
        assert ws.total_exercises == 2
        assert ws.total_entries == 6
        assert ws.current_exercise == "Incline DB Press"
        assert len(ws.plans) == 1

        # Verify bench press entries
        bench = ws.exercises[0]
        assert bench.name == "Bench Press"
        assert len(bench.entries) == 3
        assert bench.entries[0].detail == "10 reps at 60kg"
        assert bench.entries[1].detail == "8 reps at 65kg"  # Corrected
        assert bench.entries[1].rpe == 7
        assert bench.entries[2].rpe == 8

        # Verify incline entries
        incline = ws.exercises[1]
        assert incline.name == "Incline DB Press"
        assert len(incline.entries) == 3

        # Verify recall summary
        assert "2 exercises" in r["summary"]
        assert "6 total entries" in r["summary"]
        assert "Chest and triceps" in r["summary"]

        # Verify tool log captured everything
        assert len(ws.tool_log) > 10

    def test_triathlete_mixed_workout(self, executor, ws):
        """Simulates a triathlete doing swim drills + run intervals."""
        executor.execute("store_plan", {"plan_text": "Swim drills then track intervals"})

        # Swimming
        executor.execute("log_exercise_start", {"exercise": "Freestyle"})
        executor.execute("log_entry", {"detail": "400m warmup, easy"})
        executor.execute("log_entry", {"detail": "200m in 2:45"})
        executor.execute("log_entry", {"detail": "200m in 2:40", "rpe": 7})

        executor.execute("log_exercise_start", {"exercise": "Butterfly Drill"})
        executor.execute("log_entry", {"detail": "4x50m kick drill"})
        executor.execute("log_entry", {"detail": "4x50m pull drill"})

        # Transition to running
        executor.execute("log_exercise_start", {"exercise": "Track Intervals"})
        executor.execute("log_entry", {"detail": "400m in 1:25"})
        executor.execute("log_entry", {"detail": "400m in 1:28"})

        # Check state
        assert ws.total_exercises == 3
        assert ws.total_entries == 7  # 3 + 2 + 2
        assert ws.exercises[0].name == "Freestyle"
        assert ws.exercises[1].name == "Butterfly Drill"
        assert ws.exercises[2].name == "Track Intervals"

        # Recall
        r = executor.execute("recall_session", {"include_plan": True})
        assert "3 exercises" in r["summary"]
        assert "Swim drills" in r["summary"]
