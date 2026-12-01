"""Tests for the tool executor — mode enforcement, routing, error handling, logging."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from calorify.app.conversation.schema import (
    ConversationMode,
    WorkoutPhase,
    WorkoutState,
)
from calorify.voice.tools.executor import ToolExecutor, get_allowed_tools


@pytest.fixture
def mock_db():
    return MagicMock()


@pytest.fixture
def workout_state():
    return WorkoutState(phase=WorkoutPhase.AMBIENT)


@pytest.fixture
def standard_executor(mock_db):
    return ToolExecutor(
        db=mock_db, user_id="user1",
        mode=ConversationMode.STANDARD,
    )


@pytest.fixture
def workout_executor(mock_db, workout_state):
    return ToolExecutor(
        db=mock_db, user_id="user1",
        mode=ConversationMode.WORKOUT,
        phase=WorkoutPhase.AMBIENT,
        workout_state=workout_state,
    )


@pytest.fixture
def preworkout_executor(mock_db, workout_state):
    workout_state.phase = WorkoutPhase.PRE_WORKOUT
    return ToolExecutor(
        db=mock_db, user_id="user1",
        mode=ConversationMode.WORKOUT,
        phase=WorkoutPhase.PRE_WORKOUT,
        workout_state=workout_state,
    )


# =================================================================
# Mode enforcement
# =================================================================


class TestModeEnforcement:
    """Verify tools are only available in their designated modes."""

    def test_standard_tools_count(self):
        tools = get_allowed_tools(ConversationMode.STANDARD)
        assert len(tools) == 5

    def test_preworkout_has_log_exercise_start_only(self):
        tools = get_allowed_tools(ConversationMode.WORKOUT, WorkoutPhase.PRE_WORKOUT)
        assert tools == frozenset({"log_exercise_start"})

    def test_ambient_tools_count(self):
        tools = get_allowed_tools(ConversationMode.WORKOUT, WorkoutPhase.AMBIENT)
        assert len(tools) == 7

    def test_ending_has_no_tools(self):
        tools = get_allowed_tools(ConversationMode.WORKOUT, WorkoutPhase.ENDING)
        assert len(tools) == 0

    def test_onboarding_has_no_tools(self):
        tools = get_allowed_tools(ConversationMode.ONBOARDING)
        assert len(tools) == 0

    def test_standard_blocks_workout_tools(self, standard_executor):
        result = standard_executor.execute("log_entry", {"detail": "test"})
        assert result["is_error"] is True
        assert "not available" in result["error"]

    def test_workout_blocks_standard_only_tools(self, workout_executor):
        result = workout_executor.execute("fetch_memory", {"module": "nutrition"})
        assert result["is_error"] is True

    def test_preworkout_blocks_all_tools(self, preworkout_executor):
        result = preworkout_executor.execute("log_entry", {"detail": "test"})
        assert result["is_error"] is True
        result = preworkout_executor.execute("fetch_memory", {"module": "nutrition"})
        assert result["is_error"] is True

    def test_query_recent_events_in_both_modes(self, standard_executor, workout_executor):
        """query_recent_events should be available in both standard and workout ambient."""
        standard_tools = get_allowed_tools(ConversationMode.STANDARD)
        ambient_tools = get_allowed_tools(ConversationMode.WORKOUT, WorkoutPhase.AMBIENT)
        assert "query_recent_events" in standard_tools
        assert "query_recent_events" in ambient_tools


# =================================================================
# Unknown tool handling
# =================================================================


class TestUnknownTools:
    def test_nonexistent_tool(self, standard_executor):
        result = standard_executor.execute("totally_fake_tool", {})
        assert result["is_error"] is True
        assert "not available" in result["error"]


# =================================================================
# Tool logging (workout mode)
# =================================================================


class TestToolLogging:
    def test_successful_tool_logged(self, workout_executor, workout_state):
        workout_executor.execute("log_exercise_start", {"exercise": "Squats"})
        assert len(workout_state.tool_log) == 1
        log = workout_state.tool_log[0]
        assert log.tool_name == "log_exercise_start"
        assert log.params == {"exercise": "Squats"}
        assert log.result["exercise"] == "Squats"

    def test_failed_tool_logged(self, workout_executor, workout_state):
        workout_executor.execute("log_entry", {})  # missing detail
        assert len(workout_state.tool_log) == 1
        log = workout_state.tool_log[0]
        assert log.result.get("is_error") is True

    def test_blocked_tool_not_logged(self, workout_executor, workout_state):
        workout_executor.execute("fetch_memory", {"module": "nutrition"})
        # Blocked tools should still be logged (the error result)
        # Actually — blocked tools return before handler runs, but ARE logged
        # because logging happens after execute(), and blocked returns early
        # Let's check: blocked tools skip the handler and return, so tool_log
        # should NOT have an entry since we return before the log append
        assert len(workout_state.tool_log) == 0

    def test_multiple_tools_logged_in_order(self, workout_executor, workout_state):
        workout_executor.execute("log_exercise_start", {"exercise": "Bench"})
        workout_executor.execute("log_entry", {"detail": "10 reps"})
        workout_executor.execute("store_plan", {"plan": "5x5 today"})
        assert len(workout_state.tool_log) == 3
        assert workout_state.tool_log[0].tool_name == "log_exercise_start"
        assert workout_state.tool_log[1].tool_name == "log_entry"
        assert workout_state.tool_log[2].tool_name == "store_plan"

    def test_standard_mode_no_tool_log(self, standard_executor):
        """Standard mode has no workout_state, so no tool logging."""
        # This should not crash even though there's no workout_state
        standard_executor.execute("fetch_memory", {"module": "nutrition"})


# =================================================================
# Phase transition
# =================================================================


class TestPhaseTransition:
    def test_update_phase_changes_allowed_tools(self, workout_executor, workout_state):
        # Initially ambient — workout tools available
        result = workout_executor.execute("log_exercise_start", {"exercise": "Test"})
        assert "exercise" in result

        # Transition to ending — no tools
        workout_executor.update_phase(WorkoutPhase.ENDING)
        result = workout_executor.execute("log_exercise_start", {"exercise": "Test"})
        assert result["is_error"] is True
