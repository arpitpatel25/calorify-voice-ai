"""
Prompt builder for Flow 3: Pattern Update.

Given currently tracking pattern instances and newly stored events,
updates each instance with daily log entries, sequence progress,
surfacing data, and potential status changes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import (
    Conversation,
    EventStorageResult,
    PreConversationQuestion,
)
from calorify.app.patterns.active_patterns_schema import (
    ActivePatternInstance,
    DailyLogEntry,
    DayStatus,
)
from calorify.app.patterns.schema import Pattern


# ---------------------------------------------------------------------------
# LLM Response Models
# ---------------------------------------------------------------------------


class SurfacingUpdate(BaseModel):
    """Records whether and how the pattern was surfaced during conversation."""

    text_surfaced: str = Field(description="The text/guidance that was surfaced to the user")
    user_reaction: Optional[str] = Field(
        default=None,
        description="User reaction: acknowledged, dismissed, followed_guidance, ignored, or null",
    )
    guidance_followed: Optional[bool] = Field(
        default=None,
        description="Whether the user followed the guidance, if determinable",
    )


class InstanceUpdate(BaseModel):
    """Update instructions for a single tracking instance."""

    instance_id: str = Field(description="The instance_id being updated")
    updated: bool = Field(description="Whether any update was made to this instance")
    new_daily_log_entry: Optional[DailyLogEntry] = Field(
        default=None,
        description=(
            "New daily log entry to append. Include day_status: "
            "on_track, deviating, or unknown."
        ),
    )
    sequence_step_completed: Optional[str] = Field(
        default=None,
        description="Description of the sequence step completed, if any (multi_day_sequence only)",
    )
    status_change: Optional[str] = Field(
        default=None,
        description='Only "broken" or null. NEVER set to "completed" — only nightly job does that.',
    )
    broken_reason: Optional[str] = Field(
        default=None,
        description="Reason the pattern is broken, if status_change is 'broken'",
    )
    surfacing: Optional[SurfacingUpdate] = Field(
        default=None,
        description="Surfacing data if the pattern was mentioned/surfaced in conversation",
    )
    update_reasoning: str = Field(
        description="Explanation of why the instance was or was not updated",
    )


class PatternUpdateLLMResponse(BaseModel):
    """Response from the pattern update LLM call."""

    updates: list[InstanceUpdate] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are part of a health and fitness coaching system that tracks behavioral "
    "patterns in users' lives. Patterns are recurring relationships between events — "
    "for example, late dinners leading to poor sleep, or high training volume without "
    "recovery leading to decreased performance.\n\n"
    "Your job is to UPDATE currently tracking pattern instances with data from "
    "today's conversation. Each instance was previously activated because a trigger "
    "event was detected. Now you need to check if today's conversation provides "
    "new evidence about the pattern's progression.\n\n"
    "CRITICAL RULES:\n"
    "1. You can add daily log entries with day_status: on_track, deviating, or unknown.\n"
    "2. For multi_day_sequence patterns, check if the next expected step was completed.\n"
    "3. You can mark a pattern as 'broken' if the sequence was clearly interrupted "
    "   or the user explicitly acted against the pattern.\n"
    "4. NEVER mark a pattern as 'completed'. Only the nightly job can do that. "
    "   Your only allowed status_change value is 'broken' or null.\n"
    "5. Check if the pattern was surfaced (mentioned, warned about, or discussed) "
    "   during the conversation. If so, record the surfacing details.\n"
    "6. If there is no relevant information in today's conversation for an instance, "
    "   set updated=false and explain why in update_reasoning."
)


def format_tracking_instances_for_prompt(
    instances: list[ActivePatternInstance],
    pattern_map: dict[str, Pattern],
) -> str:
    """Format tracking instances and their pattern definitions for the LLM."""
    if not instances:
        return "(no tracking instances)"

    sections = []
    for inst in instances:
        pattern = pattern_map.get(inst.pattern_id)

        parts = [
            f'Instance ID: "{inst.instance_id}"',
            f"Pattern ID: {inst.pattern_id}",
            f"Status: {inst.status.value if hasattr(inst.status, 'value') else inst.status}",
            f"Triggered at: {inst.triggered_at.strftime('%Y-%m-%d')}",
        ]

        if pattern:
            parts.append(f"Pattern name: {pattern.pattern_name}")
            parts.append(f"Pattern type: {pattern.pattern_type.value}")
            parts.append(f"Description: {pattern.pattern_description}")
            parts.append(f"Modules involved: {', '.join(pattern.modules_involved)}")

            if pattern.simple_direct_data:
                parts.append(f"Trigger: {pattern.simple_direct_data.trigger_condition}")
                parts.append(f"Expected outcome: {pattern.simple_direct_data.expected_outcome}")
                parts.append(f"Typical delay: {pattern.simple_direct_data.typical_delay}")
            elif pattern.multi_day_sequence_data:
                steps_text = []
                for step in pattern.multi_day_sequence_data.sequence_steps:
                    marker = " [TRIGGER]" if step.is_trigger else ""
                    steps_text.append(f"  Day {step.day}: {step.expected_event} ({step.module}){marker}")
                parts.append(f"Sequence steps:\n" + "\n".join(steps_text))
                parts.append(f"Total days: {pattern.multi_day_sequence_data.total_days}")
            elif pattern.cyclical_data:
                parts.append(f"Cycle type: {pattern.cyclical_data.cycle_type}")
                parts.append(f"Phase: {pattern.cyclical_data.phase_or_period}")
                parts.append(f"Expected: {pattern.cyclical_data.expected_pattern}")
            elif pattern.long_term_trend_data:
                parts.append(f"Metric: {pattern.long_term_trend_data.metric}")
                parts.append(f"Direction: {pattern.long_term_trend_data.direction}")

        # Current tracking state
        if inst.relevance_window:
            parts.append(
                f"Relevance window: day {inst.relevance_window.current_day} "
                f"of {inst.relevance_window.total_days} "
                f"({inst.relevance_window.start_date.strftime('%Y-%m-%d')} "
                f"to {inst.relevance_window.end_date.strftime('%Y-%m-%d')})"
            )

        if inst.sequence_progress:
            sp = inst.sequence_progress
            parts.append(
                f"Sequence progress: step {sp.current_step}/{sp.steps_total}, "
                f"{sp.steps_completed} completed, "
                f"intact={sp.sequence_intact}"
            )
            if sp.deviation_reason:
                parts.append(f"Deviation reason: {sp.deviation_reason}")

        if inst.daily_logs:
            log_lines = []
            for log in inst.daily_logs[-5:]:  # Show last 5 logs
                status = log.day_status.value if hasattr(log.day_status, "value") else log.day_status
                log_lines.append(
                    f"  Day {log.day_number} ({log.calendar_date.strftime('%Y-%m-%d')}): "
                    f"{status} — {log.notes or 'no notes'}"
                )
            parts.append("Recent daily logs:\n" + "\n".join(log_lines))

        if inst.surfacing_history:
            parts.append(f"Times surfaced: {inst.total_times_surfaced}")

        parts.append(f"Outcome status: {inst.outcome_status}")

        sections.append("\n".join(parts))

    return "\n\n---\n\n".join(sections)


def format_events_for_prompt(event_result: EventStorageResult) -> str:
    """Format newly stored events into a readable summary for the LLM."""
    if not event_result.event_ids:
        return "(no events)"

    lines = []
    for module_name in event_result.modules_with_events:
        lines.append(f"- [{module_name}] event(s) logged")

    lines.append(f"\nEvent IDs: {', '.join(event_result.event_ids)}")
    return "\n".join(lines)


def format_transcript_for_prompt(conversation: Conversation) -> str:
    """Format the conversation transcript for the LLM."""
    transcript = conversation.transcript
    if not transcript.speech_chunks:
        return transcript.full_text or "(no transcript available)"

    lines = []
    for chunk in transcript.speech_chunks:
        speaker = "User" if chunk.speaker == "user" else "AI"
        lines.append(f"[{speaker}]: {chunk.text}")

    return "\n".join(lines)


def format_pre_conv_questions(
    questions: list[PreConversationQuestion],
) -> str:
    """Format pre-conversation questions for context."""
    if not questions:
        return "(no pre-conversation questions)"

    lines = []
    for q in questions:
        asked = "ASKED" if q.was_asked else "not asked"
        answered = ", ANSWERED" if q.user_answered else ""
        pattern_info = f" (pattern: {q.related_pattern_id})" if q.related_pattern_id else ""
        lines.append(f"- [{asked}{answered}] {q.question_text}{pattern_info}")

    return "\n".join(lines)


def build_pattern_update_prompt(
    instances: list[ActivePatternInstance],
    pattern_map: dict[str, Pattern],
    event_summary: str,
    transcript_text: str,
    pre_conv_questions_text: str,
    today: datetime,
    user_timezone: str,
) -> tuple[list[dict], type]:
    """Build the messages and response model for pattern update.

    Args:
        instances: Currently tracking pattern instances.
        pattern_map: Map of pattern_id → Pattern definition.
        event_summary: Formatted string of newly stored events.
        transcript_text: Formatted conversation transcript.
        pre_conv_questions_text: Formatted pre-conversation questions.
        today: Today's date in UTC.
        user_timezone: User's timezone string.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    instances_text = format_tracking_instances_for_prompt(instances, pattern_map)

    user_prompt = f"""CURRENTLY TRACKING PATTERN INSTANCES:
{instances_text}

NEWLY LOGGED EVENTS FROM THIS CONVERSATION:
{event_summary}

CONVERSATION TRANSCRIPT:
{transcript_text}

PRE-CONVERSATION QUESTIONS:
{pre_conv_questions_text}

TODAY'S DATE: {today.strftime('%Y-%m-%d')}
USER TIMEZONE: {user_timezone}

INSTRUCTIONS:
For each tracking instance above, determine if today's conversation provides
any new information relevant to that pattern. Return an update for EACH instance.

For each instance, consider:

1. DAILY LOG ENTRY: Should a new daily log entry be added?
   - Set the day_number to the next sequential number (check the existing logs)
   - Set calendar_date to today's date
   - Set day_status to on_track, deviating, or unknown
   - Include relevant_event_ids from the newly logged events if applicable
   - Add a brief note explaining the status

2. SEQUENCE PROGRESS (multi_day_sequence only): Was the next expected step completed?
   - If yes, describe which step was completed in sequence_step_completed

3. STATUS CHANGE: Should the pattern be marked as broken?
   - ONLY use status_change="broken" if the sequence was clearly interrupted
     or the user explicitly contradicted the pattern
   - NEVER use status_change="completed" — only the nightly job can complete patterns
   - If unsure, leave status_change as null

4. SURFACING: Was this pattern mentioned, warned about, or discussed during the conversation?
   - Check the transcript for any mention of the pattern's topic
   - Check the pre-conversation questions for pattern-related questions that were asked
   - If surfaced, record what was said, how the user reacted, and whether they followed guidance

5. If none of the above applies, set updated=false and explain why."""

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    return messages, PatternUpdateLLMResponse
