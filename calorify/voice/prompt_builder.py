"""
Mode-aware system prompt builder for voice conversations.

Assembles Layers 1-4 + 6 into a single system prompt string per LLM turn.
Layer 5 (tool definitions) is handled separately — it goes in the ``tools``
parameter of the LLM call, not in the system prompt text.

Usage::

    from calorify.voice.prompt_builder import build_system_prompt

    system_prompt = build_system_prompt(
        mode="workout",
        phase="ambient",
        user_context=user_ctx,
        workout_state=workout_state,       # None for standard mode
        question_tracking=tracking_state,  # None in ambient phase
    )

Spec reference: ``18_INFRA_ARCHITECTURE.md`` — System Prompt Architecture.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import (
    ConversationMode,
    WorkoutMode,
    WorkoutPhase,
    WorkoutState,
)
from calorify.voice.prompts import (
    LAYER_1_BASE_PERSONALITY,
    LAYER_2_ONBOARDING,
    LAYER_2_STANDARD,
    LAYER_2_WORKOUT_AMBIENT,
    LAYER_2_WORKOUT_AMBIENT_RPE_NUDGE,
    LAYER_2_WORKOUT_ASSIST_AMBIENT,
    LAYER_2_WORKOUT_ENDING,
    LAYER_2_WORKOUT_PRE,
    LAYER_2_WORKOUT_PRE_ASSIST_KICKOFF,
)

logger = logging.getLogger(__name__)


# ===================================================================
# Data classes for builder inputs
# ===================================================================


@dataclass
class UserContext:
    """User information for Layer 3 of the system prompt.

    Populated from user memory and session metadata before the
    conversation starts.
    """

    name: Optional[str] = None
    timezone: Optional[str] = None
    tone_preference: Optional[str] = None
    topics_to_avoid: list[str] = field(default_factory=list)
    rpe_education_done: bool = False
    last_conversation_description: Optional[str] = None
    # Responder fact pack (Tier 4 of the memory pipeline audit). Carries
    # a curated projection of module memories so the responder can ground
    # follow-ups in specifics (PRs, training streak, caffeine templates,
    # supplements, recent sleep, today's nutrition totals, ...). Optional
    # so older callers keep working unchanged.
    module_facts: Optional[Any] = None


@dataclass
class QuestionTrackingState:
    """Current state of question tracking for Layer 6.

    Maintained by the question tracker component during the conversation.
    Each entry is a dict with ``intent_id``, ``question_text``, ``memory_hint``,
    and optionally ``covered_how`` (for covered items).
    """

    pending: list[dict[str, Any]] = field(default_factory=list)
    covered: list[dict[str, Any]] = field(default_factory=list)


# ===================================================================
# Main builder
# ===================================================================


def build_system_prompt(
    *,
    mode: ConversationMode,
    phase: Optional[WorkoutPhase] = None,
    user_context: UserContext,
    workout_state: Optional[WorkoutState] = None,
    question_tracking: Optional[QuestionTrackingState] = None,
) -> str:
    """Assemble the full system prompt from layers.

    Parameters
    ----------
    mode:
        Conversation mode (standard, workout, onboarding).
    phase:
        Current workout phase. Required when ``mode == WORKOUT``.
    user_context:
        User preferences and session context for Layer 3.
    workout_state:
        Live workout state for Layer 4. Only used when
        ``mode == WORKOUT`` and ``phase == AMBIENT``.
    question_tracking:
        Question tracking state for Layer 6. Used in standard mode
        and workout pre-workout phase.

    Returns
    -------
    str
        The fully assembled system prompt string.
    """
    layers: list[str] = []

    # Layer 1 — Base personality (always present)
    layers.append(LAYER_1_BASE_PERSONALITY)

    # Layer 2 — Mode-specific behavior
    layers.append(_build_layer_2(mode, phase, workout_state))

    # Layer 3 — User preferences & session context
    layers.append(_build_layer_3(user_context))

    # Layer 4 — Live workout state (workout ambient only)
    if (
        mode == ConversationMode.WORKOUT
        and phase == WorkoutPhase.AMBIENT
        and workout_state is not None
    ):
        layers.append(_build_layer_4(workout_state))

    # Layer 5 — Responder fact pack (module-memory projection). Optional;
    # only added when there's something to surface so new users don't pay
    # token cost for empty sections.
    layer_5 = _build_layer_5_module_facts(user_context.module_facts)
    if layer_5:
        layers.append(layer_5)

    # Layer 6 — Question tracking (standard + workout pre-workout)
    if question_tracking is not None and _should_include_tracking(mode, phase):
        layer_6 = _build_layer_6(question_tracking)
        if layer_6:
            layers.append(layer_6)

    return "\n\n".join(layers)


# ===================================================================
# Layer builders
# ===================================================================


def _build_layer_2(
    mode: ConversationMode,
    phase: Optional[WorkoutPhase],
    workout_state: Optional[WorkoutState],
) -> str:
    """Select the correct Layer 2 template based on mode and phase."""
    if mode == ConversationMode.STANDARD:
        return LAYER_2_STANDARD

    if mode == ConversationMode.ONBOARDING:
        return LAYER_2_ONBOARDING

    # Workout mode — phase determines behavior
    if phase == WorkoutPhase.PRE_WORKOUT:
        # Assist sessions need an explicit kickoff instruction so the LLM
        # calls log_exercise_start with the routine's first exercise after
        # pre-questions complete (instead of saying "let's go" and stalling).
        # See docs/VOICE_ASSIST_FIXES.md issue #75 follow-up.
        if (
            workout_state is not None
            and workout_state.workout_mode == WorkoutMode.ASSIST
        ):
            first_ex = _first_routine_exercise(workout_state)
            if first_ex:
                return LAYER_2_WORKOUT_PRE + LAYER_2_WORKOUT_PRE_ASSIST_KICKOFF.format(
                    first_exercise=first_ex,
                )
        return LAYER_2_WORKOUT_PRE

    if phase == WorkoutPhase.ENDING:
        return LAYER_2_WORKOUT_ENDING

    # Ambient phase — check workout mode (ambient vs assist)
    if workout_state is not None and workout_state.workout_mode == WorkoutMode.ASSIST:
        prompt = _format_assist_prompt(workout_state)
    else:
        prompt = LAYER_2_WORKOUT_AMBIENT

    if workout_state is not None:
        # Append RPE nudge instruction if:
        # - user hasn't been educated about RPE
        # - hasn't been nudged yet this session
        # - at least 2 exercises started (code-enforced, don't rely on LLM counting)
        if (
            not workout_state.rpe_education_done
            and workout_state.rpe_nudge_count == 0
            and workout_state.total_exercises >= 2
        ):
            prompt += LAYER_2_WORKOUT_AMBIENT_RPE_NUDGE

        # Append user instructions if any
        if workout_state.instructions:
            latest = workout_state.instructions[-1]
            prompt += f"\n\nUSER INSTRUCTION (respect this): \"{latest.text}\""

    return prompt


def _first_routine_exercise(ws: WorkoutState) -> Optional[str]:
    """Name of the first exercise in the loaded routine, or None.

    Used by the assist-mode pre-workout prompt to tell the LLM which
    exercise to pass to log_exercise_start at kickoff.
    """
    for block in ws.blocks:
        for ex in block.exercises:
            if ex.name:
                return ex.name
    return None


def _format_assist_prompt(ws: WorkoutState) -> str:
    """Format the assist mode prompt with current routine position data."""
    block = ws.active_block
    block_name = block.name if block else "Unknown"

    exercise_name = ws.current_exercise or "Not started"
    target_description = "No target"
    progress_description = ""

    if block and block.exercises:
        current_ex = None
        for ex in block.exercises:
            if ex.name == ws.current_exercise:
                current_ex = ex
                break

        if current_ex:
            entries_done = len(current_ex.entries)
            target = current_ex.target_description or "No target"
            target_description = f"{target} ({entries_done} logged)"

            # Find next exercise across all blocks
            all_ex = ws.all_exercises
            current_idx = next(
                (i for i, e in enumerate(all_ex) if e.name == ws.current_exercise),
                -1,
            )
            if current_idx >= 0 and current_idx + 1 < len(all_ex):
                next_ex = all_ex[current_idx + 1]
                next_target = next_ex.target_description or ""
                next_suffix = f" — {next_target}" if next_target else ""
                progress_description = f"Next: {next_ex.name}{next_suffix}"
            else:
                progress_description = "Last exercise in routine"

    return LAYER_2_WORKOUT_ASSIST_AMBIENT.format(
        block_name=block_name,
        exercise_name=exercise_name,
        target_description=target_description,
        progress_description=progress_description,
    )


def _build_layer_3(ctx: UserContext) -> str:
    """Build Layer 3 — user preferences and session context."""
    lines = ["USER CONTEXT:"]

    lines.append(f"- Name: {ctx.name or 'not provided'}")
    lines.append(f"- Timezone: {ctx.timezone or 'not provided'}")

    # Current time — lets the LLM frame questions with correct temporal
    # references (e.g. "last night" instead of "today" past midnight).
    try:
        import pytz
        tz = pytz.timezone(ctx.timezone or "UTC")
        now_local = datetime.now(tz)
        lines.append(f"- Current time: {now_local.strftime('%I:%M %p, %A %B %d, %Y')}")
    except Exception:
        now_utc = datetime.now(timezone.utc)
        lines.append(f"- Current time (UTC): {now_utc.strftime('%I:%M %p, %A %B %d, %Y')}")
    lines.append(
        f"- Tone preference: {ctx.tone_preference or 'casual'}"
    )

    if ctx.topics_to_avoid:
        lines.append(f"- Topics to avoid: {', '.join(ctx.topics_to_avoid)}")

    rpe_status = (
        "User knows about RPE" if ctx.rpe_education_done
        else "User has not been introduced to RPE yet"
    )
    lines.append(f"- RPE education: {rpe_status}")

    if ctx.last_conversation_description:
        lines.append(
            f"- Last conversation: {ctx.last_conversation_description}"
        )

    return "\n".join(lines)


def _build_layer_4(ws: WorkoutState) -> str:
    """Build Layer 4 — live workout state for prompt injection.

    Only called during workout ambient phase.  Formats the WorkoutState
    into readable text the LLM can reference for context.
    """
    lines = ["CURRENT WORKOUT STATE:"]

    # Session duration
    all_ex = ws.all_exercises
    if all_ex:
        first_start = all_ex[0].started_at
        elapsed = datetime.now(timezone.utc) - first_start
        minutes = int(elapsed.total_seconds() / 60)
        lines.append(f"Session duration: {minutes} minutes")

    # Current exercise
    if ws.current_exercise and all_ex:
        current_ex = None
        for ex in all_ex:
            if ex.name == ws.current_exercise:
                current_ex = ex

        if current_ex is not None:
            ex_number = all_ex.index(current_ex) + 1
            lines.append(
                f"Current exercise: {current_ex.name} "
                f"(exercise {ex_number} of session)"
            )

            if current_ex.entries:
                lines.append(f"Entries for {current_ex.name}:")
                for entry in current_ex.entries:
                    rpe_str = f" (RPE {entry.rpe})" if entry.rpe else ""
                    lines.append(
                        f"  {entry.count}. {entry.detail}{rpe_str}"
                    )
    elif not all_ex:
        lines.append("No exercises started yet.")

    # Previous exercises (summarized)
    if ws.current_exercise and len(all_ex) > 1:
        prev = [
            ex for ex in all_ex
            if ex.name != ws.current_exercise
        ]
        if prev:
            lines.append("")
            lines.append("Previous exercises:")
            for ex in prev:
                lines.append(f"  - {ex.name}: {len(ex.entries)} entries")

    # Totals
    lines.append("")
    lines.append(
        f"Totals: {ws.total_exercises} exercises, "
        f"{ws.total_entries} entries"
    )

    # Plan
    if ws.plans:
        latest_plan = ws.plans[-1].text
        lines.append(f'Plan: "{latest_plan}"')
    else:
        lines.append("Plan: No plan stated")

    # Timer
    if ws.active_timer is not None:
        elapsed = (
            datetime.now(timezone.utc) - ws.active_timer.started_at
        ).total_seconds()
        remaining = max(0, ws.active_timer.seconds - int(elapsed))
        lines.append(f"Timer: {remaining} seconds remaining")
    else:
        lines.append("Timer: not active")

    # Activity timer (replaces legacy stopwatch)
    if ws.active_activity_timer is not None:
        elapsed = (
            datetime.now(timezone.utc) - ws.active_activity_timer.started_at
        ).total_seconds()
        lines.append(
            f"Activity timer: {ws.active_activity_timer.activity_name} "
            f"running ({int(elapsed)} seconds elapsed)"
        )
    else:
        lines.append("Activity timer: not active")

    if ws.auto_rest_seconds:
        lines.append(f"Auto-rest preference: {ws.auto_rest_seconds}s between sets")

    return "\n".join(lines)


def _build_layer_5_module_facts(module_facts: Any) -> str:
    """Render the responder fact pack as a system-prompt section.

    Returns an empty string when there's nothing to surface (new user,
    or every sub-pack came back empty), so older sessions and brand-new
    users don't pay the token cost for a header with no body.

    The rendering is delegated to ``module_fact_pack.render_fact_pack_for_prompt``
    so the schema and the prompt layout stay in one place.
    """
    if module_facts is None:
        return ""
    try:
        from calorify.voice.module_fact_pack import (
            ModuleFactPack,
            render_fact_pack_for_prompt,
        )
    except Exception:
        return ""
    # Accept either an already-built ModuleFactPack or a plain dict (e.g.
    # when reconstructed from PreConversationContext.model_dump()).
    pack: Optional[ModuleFactPack]
    if isinstance(module_facts, ModuleFactPack):
        pack = module_facts
    elif isinstance(module_facts, dict):
        try:
            pack = ModuleFactPack.model_validate(module_facts)
        except Exception:
            return ""
    else:
        return ""
    return render_fact_pack_for_prompt(pack)


def _build_layer_6(tracking: QuestionTrackingState) -> str:
    """Build Layer 6 — question tracking list.

    Only included in standard mode and workout pre-workout phase.
    """
    if not tracking.pending and not tracking.covered:
        return ""

    lines = ["TOPICS TO COVER (check these off as they get answered):"]

    # Pending topics
    lines.append("")
    lines.append("PENDING:")
    if tracking.pending:
        for item in tracking.pending:
            intent_id = item.get("intent_id", "?")
            text = item.get("question_text", "")
            hint = item.get("memory_hint")
            hint_str = f" (hint: {hint})" if hint else ""
            lines.append(f"  - [{intent_id}] {text}{hint_str}")
    else:
        lines.append("  (none)")

    # Covered topics
    lines.append("")
    lines.append("ALREADY COVERED:")
    if tracking.covered:
        for item in tracking.covered:
            intent_id = item.get("intent_id", "?")
            text = item.get("question_text", "")
            how = item.get("covered_how", "")
            how_str = f" — {how}" if how else ""
            lines.append(f"  - [{intent_id}] {text}{how_str}")
    else:
        lines.append("  (none yet)")

    # Tracking rules
    lines.append("")
    lines.append("Rules:")
    lines.append(
        "- When a pending topic gets covered (user answered, volunteered "
        'info, or declined), move it to ALREADY COVERED.'
    )
    lines.append(
        "- A topic is covered even if the answer was vague — don't re-ask."
    )
    lines.append(
        "- Cover HIGH priority topics before MEDIUM before LOW."
    )
    lines.append(
        "- Never ask all pending topics at once. One at a time, naturally."
    )
    lines.append(
        "- Use the current time from USER CONTEXT to frame questions correctly. "
        "If it's past midnight, questions about meals or activities from the "
        "previous day should say 'yesterday' or 'last night', not 'today'. "
        "For example, at 12:30 AM ask 'Did you have dinner last night?' not "
        "'Did you have dinner today?'"
    )

    return "\n".join(lines)


# ===================================================================
# Helpers
# ===================================================================


def _should_include_tracking(
    mode: ConversationMode,
    phase: Optional[WorkoutPhase],
) -> bool:
    """Determine whether Layer 6 (question tracking) should be included."""
    if mode == ConversationMode.STANDARD:
        return True
    if mode == ConversationMode.ONBOARDING:
        return True
    if mode == ConversationMode.WORKOUT and phase == WorkoutPhase.PRE_WORKOUT:
        return True
    return False
