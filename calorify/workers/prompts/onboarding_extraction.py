"""
Prompt builder for onboarding answer extraction.

After any conversation (onboarding mode or standard), this prompt
extracts which onboarding topics were covered and what the answers
are. It runs on every conversation where there are pending topics.

Voice onboarding topics capture concrete recent data (training
sessions, sleep logs, soreness, injuries, energy/stress, alcohol).
The extracted data is used to create real events with
logged_via=ONBOARDING so the recovery engine has data from day 1.

The LLM receives:
- The conversation transcript
- The list of pending topics with their capture instructions
- Already completed topics (to avoid re-extraction)

And returns structured data per topic.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Structured Output Models
# ---------------------------------------------------------------------------


class ExtractedTrainingSession(BaseModel):
    """A single training session extracted from conversation."""

    date_description: str = Field(
        description="When it happened: 'yesterday', 'Monday', '3 days ago', etc.",
    )
    training_type: str = Field(
        description="'strength', 'cardio', 'sport_specific', or 'mobility'",
    )
    description: str = Field(
        description=(
            "What the user said about the session: 'leg day', 'push day', "
            "'ran 5k', 'played basketball', etc."
        ),
    )
    rpe_estimate: Optional[int] = Field(
        None,
        description=(
            "Estimated RPE 1-10 from user's description. "
            "'easy' → 4-5, 'moderate' → 6, 'tough/hard' → 7-8, "
            "'brutal/crushed me' → 9-10. Null if not mentioned."
        ),
    )
    duration_minutes: Optional[int] = Field(
        None,
        description="Approximate duration in minutes. Null if not mentioned.",
    )
    muscle_groups: list[str] = Field(
        default_factory=list,
        description=(
            "Muscle groups mentioned: 'legs', 'chest', 'back', 'shoulders', "
            "'arms', 'core', 'full_body'. Empty if not specific."
        ),
    )


class ExtractedSleepNight(BaseModel):
    """A single night of sleep extracted from conversation."""

    date_description: str = Field(
        description="Which night: 'last night', 'night before last', 'Monday night', etc.",
    )
    duration_hours: Optional[float] = Field(
        None,
        description="Approximate hours. Null if not mentioned.",
    )
    quality_estimate: Optional[int] = Field(
        None,
        description=(
            "Estimated quality 1-10 from user's description. "
            "'terrible' → 2-3, 'not great' → 4, 'okay' → 5-6, "
            "'pretty good' → 7, 'great/amazing' → 8-9. Null if not mentioned."
        ),
    )


class ExtractedSorenessArea(BaseModel):
    """A single sore body area."""

    body_part: str = Field(
        description=(
            "One of: 'legs', 'back', 'chest', 'shoulders', 'arms', "
            "'core', 'glutes', 'calves', 'neck', 'full_body'"
        ),
    )
    severity: int = Field(
        description=(
            "1-10. 'mild/a little' → 3-4, 'moderate/pretty sore' → 5-6, "
            "'bad/really sore' → 7-8, 'terrible/can barely move' → 9-10."
        ),
    )


class ExtractedInjury(BaseModel):
    """An active injury reported during onboarding."""

    body_part: str = Field(
        description=(
            "One of: 'shoulder', 'knee', 'lower_back', 'ankle', 'wrist', "
            "'elbow', 'hip', 'neck', 'hamstring', 'quad', 'calf', 'foot', 'other'"
        ),
    )
    side: Optional[str] = Field(
        None,
        description="'left', 'right', 'both', or null if not specified.",
    )
    pain_level: int = Field(
        description="1-10 from description. 'mild' → 3-4, 'moderate' → 5-6, 'bad/severe' → 7-8.",
    )
    description: str = Field(
        description="What the user said about it.",
    )
    duration_description: Optional[str] = Field(
        None,
        description="How long they've had it: 'a few weeks', 'couple months', etc.",
    )


class ExtractedAlcohol(BaseModel):
    """Alcohol consumption from a recent day."""

    date_description: str = Field(
        description="When: 'last night', 'two days ago', etc.",
    )
    total_standard_drinks: float = Field(
        description=(
            "Approximate standard drinks. 'a couple beers' → 2, "
            "'a glass of wine' → 1, 'went out drinking' → 4-5."
        ),
    )


class ExtractedTopic(BaseModel):
    """A single onboarding topic extracted from the conversation.

    For UI onboarding topics (name, age, gender, etc.) the captured_value
    field is used.  For voice onboarding topics (recent_training,
    recent_sleep, etc.) the structured sub-fields are used instead.
    """

    topic_id: str = Field(
        description="The topic ID that was answered",
    )
    captured_value: str = Field(
        default="",
        description=(
            "For simple topics (name, age, gender, etc.): the value. "
            "For structured topics: a brief text summary."
        ),
    )
    raw_user_response: str = Field(
        description=(
            "The exact quote or close paraphrase of what the user said."
        ),
    )
    question_asked: Optional[str] = Field(
        None,
        description=(
            "What question the AI asked that led to this answer. "
            "Null if the user volunteered the information unprompted."
        ),
    )
    confidence: str = Field(
        description=(
            "'high' = clear, unambiguous. "
            "'medium' = somewhat vague but usable. "
            "'low' = ambiguous."
        ),
    )

    # Structured data for voice onboarding topics
    training_sessions: list[ExtractedTrainingSession] = Field(
        default_factory=list,
        description="For recent_training: list of sessions described.",
    )
    sleep_nights: list[ExtractedSleepNight] = Field(
        default_factory=list,
        description="For recent_sleep: list of nights described.",
    )
    soreness_areas: list[ExtractedSorenessArea] = Field(
        default_factory=list,
        description="For current_soreness: list of sore areas.",
    )
    overall_soreness: Optional[int] = Field(
        None,
        description="For current_soreness: overall 1-10 if mentioned.",
    )
    injuries: list[ExtractedInjury] = Field(
        default_factory=list,
        description="For current_injuries: list of injuries.",
    )
    energy_level: Optional[int] = Field(
        None,
        description=(
            "For current_wellness: energy 1-10. "
            "'low/tired' → 3-4, 'okay' → 5-6, 'good' → 7, 'great' → 8-9."
        ),
    )
    stress_level: Optional[int] = Field(
        None,
        description=(
            "For current_wellness: stress 1-10. "
            "'chill/relaxed' → 2-3, 'normal' → 4-5, 'stressed' → 7-8."
        ),
    )
    mood: Optional[int] = Field(
        None,
        description="For current_wellness: mood 1-10 if mentioned.",
    )
    alcohol_entries: list[ExtractedAlcohol] = Field(
        default_factory=list,
        description="For recent_alcohol: list of drinking occasions.",
    )
    cycle_phase: Optional[str] = Field(
        None,
        description=(
            "For menstrual_confirmation: 'menstrual', 'follicular', "
            "'ovulation', 'luteal', or free text."
        ),
    )
    no_items: bool = Field(
        default=False,
        description=(
            "True if the user explicitly said 'no' for this topic: "
            "no training, no soreness, no injuries, no alcohol, etc."
        ),
    )


class OnboardingExtractionResponse(BaseModel):
    """LLM response for onboarding extraction from a conversation."""

    topics_extracted: list[ExtractedTopic] = Field(
        default_factory=list,
        description=(
            "List of onboarding topics answered in this conversation."
        ),
    )
    extraction_notes: Optional[str] = Field(
        None,
        description=(
            "Any notes about ambiguities, partial answers, or topics "
            "the user seemed to avoid."
        ),
    )


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the onboarding data extractor for CalorifyAI. Your job is "
    "to read a conversation transcript and extract onboarding information "
    "the user provided.\n\n"
    "Be precise and evidence-based:\n"
    "- Only extract what the user explicitly stated — never infer or guess.\n"
    "- If the user was vague, mark confidence as 'medium' or 'low'.\n"
    "- If a topic was discussed but no clear answer was given, do not "
    "extract it.\n"
    "- One user sentence may cover multiple topics — extract all.\n"
    "- For numeric estimates (RPE, sleep quality, pain, energy, stress), "
    "map descriptive language to 1-10 scales using the guidance in each "
    "field's description.\n"
    "- If the user says 'no' to a topic (no training, no soreness, no "
    "injuries, no alcohol), still extract it with no_items=true.\n"
    "- For training sessions: extract each session the user described "
    "as a separate entry. Don't combine multiple days into one.\n"
    "- For sleep: extract each night separately."
)


def build_onboarding_extraction_prompt(
    transcript_text: str,
    pending_topics: list[dict[str, Any]],
    completed_topics: list[str],
) -> tuple[list[dict], type]:
    """Build the prompt for extracting onboarding answers from a transcript.

    Args:
        transcript_text: The full conversation transcript.
        pending_topics: List of topic definitions that haven't been answered.
        completed_topics: List of topic IDs already answered (skip these).

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    user_parts.append(
        "TASK: Extract onboarding answers from this conversation transcript."
    )

    # Already completed topics
    if completed_topics:
        user_parts.append(
            f"\nALREADY COMPLETED (do NOT re-extract these):\n"
            f"{', '.join(completed_topics)}"
        )

    # Pending topics to look for
    user_parts.append(
        f"\n{'='*55}\nTOPICS TO LOOK FOR\n{'='*55}\n"
    )
    user_parts.append(
        "Check if ANY of the following topics were discussed or "
        "answered in the conversation.\n"
    )

    for topic in pending_topics:
        user_parts.append(f"\nTOPIC: {topic['topic_id']} ({topic['display_name']})")
        user_parts.append(f"  What to capture: {', '.join(topic['capture_fields'])}")
        user_parts.append(f"  Complete when: {topic['completed_when']}")
        user_parts.append(f"  Capture instruction: {topic['capture_instruction']}")

    # Transcript
    user_parts.append(
        f"\n{'='*55}\nCONVERSATION TRANSCRIPT\n{'='*55}\n"
    )
    user_parts.append(transcript_text)

    # Instructions
    user_parts.append(
        f"\n{'='*55}\nINSTRUCTIONS\n{'='*55}\n"
    )
    user_parts.append("""
For each topic that was discussed and answered in the transcript, extract
structured data using the appropriate fields:

VOICE ONBOARDING TOPICS (structured event data):

- recent_training: Populate training_sessions list. Each session should have
  date_description, training_type, description, rpe_estimate (from how hard
  they said it was), duration_minutes, and muscle_groups. Set captured_value
  to a brief summary like "3 sessions this week: legs Monday, back Wednesday,
  ran yesterday". If user said "I haven't trained recently", set no_items=true.

- recent_sleep: Populate sleep_nights list. Each night should have
  date_description, duration_hours, and quality_estimate. Set captured_value
  to summary like "7h last night (good), 6h night before (rough)". If not
  discussed, don't extract.

- current_soreness: Populate soreness_areas list and overall_soreness. Each
  area has body_part and severity (1-10). Set captured_value to summary like
  "legs 6/10, back 4/10". If user said "not sore", set no_items=true.

- current_injuries: Populate injuries list. Each has body_part, side,
  pain_level, description, duration_description. Set captured_value to summary.
  If user said "no injuries", set no_items=true.

- current_wellness: Set energy_level, stress_level, and mood (all 1-10 where
  mentioned). Set captured_value to summary like "energy 7, stress low".

- recent_alcohol: Populate alcohol_entries list. Each has date_description
  and total_standard_drinks. If user said "no", set no_items=true.

- menstrual_confirmation: Set cycle_phase if mentioned.

UI ONBOARDING TOPICS (simple values — less common in voice, but may appear):

- name: captured_value = the name
- age: captured_value = the number
- gender: captured_value = "male", "female", or "other"
- sport_type: captured_value = the activity
- training_experience: captured_value = approximate years or classification
- training_frequency: captured_value = days/week
- sleep_habits: captured_value = hours and quality
- upcoming_events: captured_value = event and date, or "none"

GENERAL RULES:
- If a topic was NOT discussed at all, do NOT include it.
- If the user gave a partial answer, include it with medium/low confidence.
- If the user declined ("I don't want to answer"), note in extraction_notes.
- Set raw_user_response to the exact quote from the transcript.
- Set question_asked to what the AI asked (null if user volunteered).""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, OnboardingExtractionResponse
