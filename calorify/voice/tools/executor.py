"""
Tool executor — routes LLM tool calls to the correct handler.

Responsibilities:
    1. Enforce mode/phase restrictions (only allow permitted tools).
    2. Route tool calls to the correct handler function.
    3. Log every execution to ``WorkoutState.tool_log`` (workout mode).
    4. Handle errors gracefully (return error dict, never crash).

Usage::

    executor = ToolExecutor(db=db, user_id=user_id, workout_state=ws)
    result = executor.execute("log_entry", {"detail": "10 reps at 60kg"})

Spec reference: ``18_INFRA_ARCHITECTURE.md`` — Tool Calling.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import (
    ConversationMode,
    ToolExecution,
    WorkoutPhase,
    WorkoutState,
)

logger = logging.getLogger(__name__)

# Type alias for tool handler functions.
# Each handler receives (db, user_id, params, workout_state?) and returns a dict.
ToolHandler = Callable[..., dict[str, Any]]


# ===================================================================
# Tool availability per mode + phase
# ===================================================================

_STANDARD_TOOLS = frozenset({
    "fetch_memory",
    "query_recent_events",
    "calculate_average",
    "compare_periods",
    "find_correlation",
})

_WORKOUT_PRE_TOOLS: frozenset[str] = frozenset({
    "log_exercise_start",  # Triggers transition to AMBIENT when called
})

_WORKOUT_AMBIENT_TOOLS = frozenset({
    "log_entry",
    "log_exercise_start",
    "correct_entry",
    "start_timer",
    "recall_session",
    "store_plan",
    "query_recent_events",
})


def get_allowed_tools(
    mode: ConversationMode,
    phase: Optional[WorkoutPhase] = None,
) -> frozenset[str]:
    """Return the set of tool names allowed for the given mode/phase."""
    if mode == ConversationMode.STANDARD:
        return _STANDARD_TOOLS
    if mode == ConversationMode.WORKOUT:
        if phase == WorkoutPhase.PRE_WORKOUT:
            return _WORKOUT_PRE_TOOLS
        if phase == WorkoutPhase.AMBIENT:
            return _WORKOUT_AMBIENT_TOOLS
    return frozenset()


# ===================================================================
# Tool registry — maps tool names to handler functions
# ===================================================================

_TOOL_REGISTRY: dict[str, ToolHandler] = {}


def register_tool(name: str, handler: ToolHandler) -> None:
    """Register a tool handler. Called at module import time."""
    _TOOL_REGISTRY[name] = handler


def _load_tools() -> None:
    """Import all tool modules to trigger registration.

    Called lazily on first ``ToolExecutor`` creation to avoid circular
    imports while ensuring all tools are available.
    """
    if _TOOL_REGISTRY:
        return  # Already loaded

    import calorify.voice.tools.standard.fetch_memory  # noqa: F401
    import calorify.voice.tools.standard.query_recent_events  # noqa: F401
    import calorify.voice.tools.standard.calculate_average  # noqa: F401
    import calorify.voice.tools.standard.compare_periods  # noqa: F401
    import calorify.voice.tools.standard.find_correlation  # noqa: F401
    import calorify.voice.tools.workout.log_entry  # noqa: F401
    import calorify.voice.tools.workout.log_exercise_start  # noqa: F401
    import calorify.voice.tools.workout.correct_entry  # noqa: F401
    import calorify.voice.tools.workout.start_timer  # noqa: F401
    import calorify.voice.tools.workout.recall_session  # noqa: F401
    import calorify.voice.tools.workout.store_plan  # noqa: F401


# ===================================================================
# Tool executor
# ===================================================================


class ToolExecutor:
    """Executes LLM tool calls within the constraints of the current mode.

    Parameters
    ----------
    db:
        PyMongo database instance for query tools.
    user_id:
        The authenticated user's ID.
    mode:
        Current conversation mode.
    phase:
        Current workout phase (only relevant for workout mode).
    workout_state:
        Mutable WorkoutState for workout tools to read/write.
        None for standard mode conversations.
    """

    def __init__(
        self,
        *,
        db: Database,
        user_id: str,
        mode: ConversationMode,
        phase: Optional[WorkoutPhase] = None,
        workout_state: Optional[WorkoutState] = None,
        on_phase_transition: Optional[Any] = None,
    ) -> None:
        _load_tools()
        self.db = db
        self.user_id = user_id
        self.mode = mode
        self.phase = phase
        self.workout_state = workout_state
        self._allowed = get_allowed_tools(mode, phase)
        self._on_phase_transition = on_phase_transition

    def update_phase(self, phase: WorkoutPhase) -> None:
        """Update the phase and recalculate allowed tools."""
        self.phase = phase
        self._allowed = get_allowed_tools(self.mode, phase)

    def execute(
        self,
        tool_name: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a tool call and return the result.

        Parameters
        ----------
        tool_name:
            Name of the tool to execute.
        params:
            Parameters from the LLM's tool call.

        Returns
        -------
        dict:
            Tool result. On error, returns ``{"error": str, "is_error": True}``.
        """
        # Normalize params — LLM may pass None
        if params is None:
            params = {}

        # Enforce mode/phase restrictions
        if tool_name not in self._allowed:
            logger.warning(
                "Tool '%s' not allowed in mode=%s phase=%s",
                tool_name, self.mode, self.phase,
            )
            return {
                "error": f"Tool '{tool_name}' is not available in the current mode.",
                "is_error": True,
            }

        # Look up handler
        handler = _TOOL_REGISTRY.get(tool_name)
        if handler is None:
            logger.error("Tool '%s' not found in registry", tool_name)
            return {
                "error": f"Unknown tool: '{tool_name}'",
                "is_error": True,
            }

        # Execute
        try:
            result = handler(
                db=self.db,
                user_id=self.user_id,
                params=params,
                workout_state=self.workout_state,
            )
        except Exception:
            logger.exception("Tool '%s' failed", tool_name)
            result = {
                "error": f"Tool '{tool_name}' encountered an error.",
                "is_error": True,
            }

        # Log execution to WorkoutState (workout mode only)
        if self.workout_state is not None:
            self.workout_state.tool_log.append(ToolExecution(
                tool_name=tool_name,
                params=params,
                result=result,
            ))

        # Auto-transition: PRE_WORKOUT → AMBIENT on first log_exercise_start
        if (
            tool_name == "log_exercise_start"
            and self.phase == WorkoutPhase.PRE_WORKOUT
            and self._on_phase_transition
        ):
            logger.info("Auto-transitioning to AMBIENT (log_exercise_start called)")
            self._on_phase_transition(WorkoutPhase.AMBIENT)

        return result
