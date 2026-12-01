"""
Prompt builder for Flow 1 Step 1: Module Identification.

Given a conversation transcript, identifies which of the 17 modules
have loggable event data.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import Conversation, ConversationMode, SpeechChunk
from calorify.core.registry import registry


# ---------------------------------------------------------------------------
# LLM Response Model
# ---------------------------------------------------------------------------


class ModuleMatch(BaseModel):
    """A single module identified as having loggable event data."""

    module_name: str = Field(description="Module name (must be a valid module)")
    relevant_snippet: str = Field(description="The part of the transcript containing the data")
    estimated_event_count: int = Field(description="Estimated number of events to extract")


class ModuleIdentificationLLMResponse(BaseModel):
    """Response from the module identification LLM call."""

    modules_with_events: list[ModuleMatch] = Field(default_factory=list)
    no_events_found: bool = Field(description="True if no loggable events found in transcript")


# ---------------------------------------------------------------------------
# Transcript Formatting
# ---------------------------------------------------------------------------


def flatten_transcript(speech_chunks: list[SpeechChunk]) -> str:
    """Flatten speech chunks into a readable speaker-labeled transcript."""
    if not speech_chunks:
        return "(empty transcript)"

    lines = []
    for chunk in speech_chunks:
        speaker = "User" if chunk.speaker == "user" else "AI"
        lines.append(f"{speaker}: {chunk.text}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are part of a health and fitness tracking system called CalorifyAI. "
    "Your job is to identify which health modules have loggable event data "
    "in a conversation transcript. Be precise — only identify modules where "
    "the user explicitly provided data that should be recorded as an event."
)


def build_module_identification_prompt(conversation: Conversation) -> tuple[list[dict], type]:
    """Build the messages and response model for module identification.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    # Flatten transcript
    transcript_text = flatten_transcript(conversation.transcript.speech_chunks)

    # Get module descriptions from registry
    descriptions = registry.get_all_descriptions()
    module_list = "\n".join(
        f"- {name}: {desc}" for name, desc in descriptions.items()
    )

    # Build user prompt
    user_parts = []

    # Mode context
    mode = conversation.mode.value
    user_parts.append(f"CONVERSATION MODE: {mode}")

    # Transcript
    user_parts.append(f"\nTRANSCRIPT:\n{transcript_text}")

    # Workout state (if workout mode)
    if conversation.mode == ConversationMode.WORKOUT:
        # Check for workout_state_text in the conversation
        # The text engine stores this; the structured WorkoutState may also be available
        workout_state_text = getattr(conversation, 'workout_state_text', None)
        if workout_state_text:
            user_parts.append(
                f"\nWORKOUT STATE SUMMARY:\n{workout_state_text}\n\n"
                "Note: This is a workout session. The workout state summary above "
                "contains structured exercise data tracked during the session. "
                "Training events should be identified based on this data. "
                "However, the user may have mentioned other modules during the "
                "workout — identify those from the transcript."
            )

    # Available modules
    user_parts.append(f"\nAVAILABLE MODULES:\n{module_list}")

    # Instructions
    user_parts.append("""
INSTRUCTIONS:
Identify which modules have loggable event data in this transcript.

A module has loggable data if the user explicitly mentioned something that
should be recorded as a health event — not just a passing reference or question.

Rules:
- "I had eggs for breakfast" → nutrition (loggable: describes a meal)
- "How much protein should I eat?" → NOT nutrition (question, no data to log)
- "My shoulder has been hurting" → injury (loggable: reports an injury)
- "I slept terribly" → sleep (loggable: reports sleep quality)
- "What exercises should I do?" → NOT training (question, no data)
- "I feel really low energy" → energy (loggable: reports energy level)
- "Had a coffee at 4pm" → caffeine (loggable: reports caffeine intake)
- "I took creatine this morning" → supplements (loggable: reports supplement)
- "Feeling stressed about work" → mental_state (loggable: reports stress)
- "My weight is 82kg" → body_composition (loggable: reports weight)
- "Bench press, 3 sets of 5 at 100 kilos" → training (loggable: strength session)
- "Did 20 minutes on the treadmill walking" → training (loggable: cardio session)
- "Did 30 minutes of yoga focused on hips" → training (loggable: mobility session)
- "Played basketball for an hour with friends" → training (loggable: sport-specific session)

Note: training covers ALL physical activity types — strength, cardio
(running / cycling / walking / swimming / rowing / treadmill / etc.),
sport-specific (basketball / soccer / tennis / climbing / martial arts /
boxing / golf / etc.), and mobility (yoga / stretching / foam rolling /
PT / massage). Don't restrict it to weight training only.

Only include modules where there is concrete data to extract and store.
Include the relevant transcript snippet for each module — this will be used
for targeted extraction in the next step.

If no loggable events are found, set no_events_found to true.""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, ModuleIdentificationLLMResponse
