"""
Prompt builder for Flow 4 Phase 1: Core Memory Update.

Given a conversation transcript and the current VoiceAIMemory (core profile),
determines what profile fields, preferences, goals, and recent mentions
should be updated.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import Conversation, EventStorageResult
from calorify.workers.prompts.post_conversation.module_identification import (
    flatten_transcript,
)


# ---------------------------------------------------------------------------
# LLM Response Models
# ---------------------------------------------------------------------------


class FieldUpdate(BaseModel):
    """A single field update to apply to core memory."""

    field_path: str = Field(
        description="Dot-notation path within the memory document (e.g. 'user_profile.weight_kg')",
    )
    new_value: str = Field(description="The new value to set (as a string)")
    source_quote: str = Field(
        description="Direct quote from the transcript that justifies this update",
    )


class NewGoal(BaseModel):
    """A new goal to add to the user's goal list."""

    module: str = Field(description="Which health module the goal relates to")
    description: str = Field(description="What the user wants to achieve")
    target_value: Optional[str] = Field(
        None, description="Measurable target if specified (e.g. '80kg', '10km')",
    )
    target_date: Optional[str] = Field(
        None, description="Target date if specified (ISO format)",
    )


class GoalStatusChange(BaseModel):
    """A status change for an existing goal."""

    goal_description: str = Field(
        description="Description of the existing goal being changed",
    )
    new_status: str = Field(
        description="New status (e.g. 'achieved', 'abandoned', 'paused')",
    )
    reason: str = Field(description="Why the status changed, based on conversation")


class FocusChange(BaseModel):
    """A change to the user's current focus areas."""

    action: str = Field(description="'add' or 'remove'")
    focus_area: str = Field(description="The focus area being added or removed")


class GoalUpdates(BaseModel):
    """All goal-related changes from this conversation."""

    new_goals: list[NewGoal] = Field(default_factory=list)
    status_changes: list[GoalStatusChange] = Field(default_factory=list)
    focus_changes: list[FocusChange] = Field(default_factory=list)


class NewMention(BaseModel):
    """A new topic or item the user mentioned for the first time."""

    mention: str = Field(description="What was mentioned (e.g. 'knee pain', 'marathon')")
    category: str = Field(
        description="Category of mention (e.g. 'injury', 'goal', 'concern', 'preference')",
    )
    related_module: Optional[str] = Field(
        None, description="Which health module this relates to",
    )
    actionable: bool = Field(
        default=False,
        description="Whether this mention implies the system should do something",
    )


class MentionUpdates(BaseModel):
    """All mention-related changes from this conversation."""

    new_mentions: list[NewMention] = Field(default_factory=list)
    re_mentions: list[str] = Field(
        default_factory=list,
        description="Previously known mentions that came up again (update last_mentioned timestamp)",
    )


class CoreMemoryUpdateLLMResponse(BaseModel):
    """Response from the core memory update LLM call."""

    profile_updates: list[FieldUpdate] = Field(default_factory=list)
    preference_updates: list[FieldUpdate] = Field(default_factory=list)
    goal_updates: GoalUpdates = Field(default_factory=GoalUpdates)
    recent_mention_updates: MentionUpdates = Field(default_factory=MentionUpdates)


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the memory update engine for CalorifyAI, a health and fitness "
    "tracking system. Your job is to analyze a completed conversation and "
    "determine what changes should be made to the user's core memory — their "
    "profile, preferences, goals, and recent mentions.\n\n"
    "Be conservative: only update fields when the user has clearly stated "
    "something new or different. Do not infer preferences or goals the user "
    "did not express. If the conversation is purely transactional (e.g., "
    "logging a meal with no new information), return empty update lists."
)


def build_core_memory_update_prompt(
    conversation: Conversation,
    current_memory: dict[str, Any],
    event_result: Optional[EventStorageResult] = None,
) -> tuple[list[dict], type]:
    """Build the messages and response model for core memory update.

    Args:
        conversation: The completed Conversation document.
        current_memory: The current VoiceAIMemory document (dict from MongoDB).
        event_result: Results from Flow 1 (optional, for context).

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    # Flatten transcript
    transcript_text = flatten_transcript(conversation.transcript.speech_chunks)

    # Extract relevant sections from current memory
    user_profile = current_memory.get("user_profile", {})
    preferences = current_memory.get("preferences", {})
    goals = current_memory.get("goals", {})
    recent_mentions = current_memory.get("recent_mentions", [])

    user_parts = []

    # Mode context
    mode = conversation.mode.value
    user_parts.append(f"CONVERSATION MODE: {mode}")

    # Transcript
    user_parts.append(f"\nFULL TRANSCRIPT:\n{transcript_text}")

    # Current core memory
    user_parts.append(f"\nCURRENT USER PROFILE:\n{_format_dict(user_profile)}")
    user_parts.append(f"\nCURRENT PREFERENCES:\n{_format_dict(preferences)}")
    user_parts.append(f"\nCURRENT GOALS:\n{_format_dict(goals)}")
    user_parts.append(
        f"\nCURRENT RECENT MENTIONS:\n{_format_list(recent_mentions)}"
    )

    # Events stored summary (if available)
    if event_result and event_result.modules_with_events:
        events_summary = ", ".join(
            f"{m} ({event_result.events_stored} total)"
            for m in event_result.modules_with_events
        )
        user_parts.append(f"\nEVENTS STORED THIS CONVERSATION: {events_summary}")

    # Instructions
    user_parts.append("""
INSTRUCTIONS:
Analyze the conversation and determine what core memory updates are needed.

PROFILE UPDATES (profile_updates):
- Update user_profile fields when the user states personal info (weight, age,
  height, injuries, conditions, etc.) that is new or different from current.
- Use dot-notation field_path (e.g. "user_profile.weight_kg").
- Include the direct quote from the transcript.

PREFERENCE UPDATES (preference_updates):
- Update preferences when the user expresses a clear preference.
- Only for explicitly stated preferences, not inferred ones.
- You MUST use one of the EXACT field_path values below (copy-paste), and
  new_value MUST match the type shown. Anything else will be rejected.

  # preferences.dietary
  preferences.dietary.type                      (enum: vegetarian | vegan | pescatarian | omnivore | keto | paleo | mediterranean | other)
  preferences.dietary.eating_style              (enum: flexible | strict | intuitive | scheduled)
  preferences.dietary.restrictions              (list of strings — send as a JSON array: ["gluten", "dairy"])
  preferences.dietary.food_preferences          (list of strings — JSON array)

  # preferences.training
  preferences.training.training_modality        (list of strings — JSON array)
  preferences.training.environment              (enum: gym | home | outdoors | mixed)
  preferences.training.training_partner         (free string)

  # preferences.lifestyle
  preferences.lifestyle.workout_timing_preference (enum: morning | afternoon | evening | flexible)
  preferences.lifestyle.sleep_routine_preference  (list of strings — JSON array)
  preferences.lifestyle.typical_schedule          (enum: 9_to_5 | shift_work | flexible | student)

  # preferences.alcohol
  preferences.alcohol.drinks_alcohol             (bool: "true" or "false")
  preferences.alcohol.preferred_drinks           (list of strings — JSON array)
  preferences.alcohol.typical_frequency          (enum: daily | weekends | occasionally | rarely | never)
  preferences.alcohol.typical_amount             (free string)

  # preferences.contextual
  preferences.contextual.work_type               (free string)
  preferences.contextual.stress_management_methods (list of strings — JSON array)

  # preferences.communication
  preferences.communication.preferred_name       (free string)
  preferences.communication.tone_preference      (enum: warm | direct | playful | professional)
  preferences.communication.detail_level         (enum: brief | moderate | detailed)
  preferences.communication.asks_follow_up_questions (bool: "true" or "false")

- For ENUM fields, new_value MUST be one of the listed values exactly. Do not
  paraphrase ("Works out 4 days/week" is NOT a valid typical_schedule).
- For LIST fields, new_value MUST be a JSON array string, e.g.
  '["consistent_schedule", "no screens after 10pm"]'. Do not send a sentence.
- For BOOL fields, new_value MUST be exactly "true" or "false".
- If the user hasn't clearly stated one of the above, do NOT emit an update.
  Free-form information belongs in recent_mention_updates, not here.

GOAL UPDATES (goal_updates):
- new_goals: When the user states a new goal ("I want to lose 5kg",
  "I'm training for a marathon").
- status_changes: IMPORTANT — carefully compare what the user said against
  the CURRENT GOALS list above. If the user says they achieved something
  that matches an existing goal, mark it as "achieved". Examples:
  - Current goal: "Bench press 50kg for 4x8" + User says "I hit 50kg for
    4 sets of 8" → status_change to "achieved"
  - Current goal: "Reach 60kg body weight" + User says "I weighed in at
    60 today" → status_change to "achieved"
  - "I'm giving up on the 5K" → status_change to "abandoned"
  - "I'm pausing my diet" → status_change to "paused"
  Match loosely — "I finally hit my bench press goal" clearly refers to the
  bench press goal even without restating the exact numbers.
  CRITICAL: In goal_description, use the EXACT description string from the
  CURRENT GOALS list above (copy-paste it). This is used for database
  matching. Do NOT paraphrase or reword it.
- focus_changes: When the user shifts focus areas ("I want to focus more
  on sleep", "I'm done worrying about calories").

RECENT MENTION UPDATES (recent_mention_updates):
- new_mentions: First-time mentions of notable topics. These include:
  - Injuries or physical concerns ("my knee has been hurting")
  - Life events or schedule changes ("traveling to Delhi next week")
  - Dietary experiments or changes ("trying intermittent fasting", "going keto")
  - New activities or hobbies ("started swimming")
  - Health concerns ("been feeling dizzy lately")
  NOT routine logging data like "I had eggs for breakfast".
- re_mentions: Topics from the existing mentions list that came up again.

Rules:
- Be conservative — only include updates with clear evidence in the transcript.
- Do not update fields with values the user didn't state.
- A meal log ("I had eggs") is NOT a mention — it's a routine event.
- "I've been trying intermittent fasting" IS a new mention (dietary experiment).
- "My knee has been hurting" IS a new mention (injury concern).
- "I want to bulk" IS a new goal.
- Return empty lists if no updates are needed.""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, CoreMemoryUpdateLLMResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _format_dict(d: dict[str, Any]) -> str:
    """Format a dict into a readable string for the prompt."""
    import json

    if not d:
        return "(empty)"
    return json.dumps(d, indent=2, default=str)


def _format_list(lst: list[Any]) -> str:
    """Format a list into a readable string for the prompt."""
    import json

    if not lst:
        return "(empty)"
    return json.dumps(lst, indent=2, default=str)
