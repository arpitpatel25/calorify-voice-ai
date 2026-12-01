"""
Prompt builder for Flow 1 Step 2: Per-Module Event Extraction.

For each identified module, extracts structured events from the
transcript (or workout state for training in workout mode).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import Conversation, ConversationMode
from calorify.core.registry import registry


# ---------------------------------------------------------------------------
# Wrapper Response Model
# ---------------------------------------------------------------------------


def _make_extraction_response_model(module_llm_schema: type) -> type:
    """Dynamically create a response model wrapping a typed list of module events.

    OpenAI structured output requires explicit types — ``list[dict[str, Any]]``
    fails schema validation. This function creates a concrete model like:

        class NutritionExtractionResponse(BaseModel):
            events: list[NutritionEventLLMResponse]
            extraction_notes: Optional[str]

    The model is cached per module schema to avoid re-creation.
    """
    model_name = f"{module_llm_schema.__name__}ExtractionWrapper"

    # Check cache
    if model_name in _extraction_model_cache:
        return _extraction_model_cache[model_name]

    from pydantic import create_model

    model = create_model(
        model_name,
        events=(list[module_llm_schema], Field(default_factory=list, description="Extracted events")),
        extraction_notes=(Optional[str], Field(None, description="Notes on ambiguity")),
    )
    _extraction_model_cache[model_name] = model
    return model


_extraction_model_cache: dict[str, type] = {}


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are a precise health data extraction engine for CalorifyAI. "
    "Extract structured event data from conversation transcripts. "
    "Only extract data the user explicitly stated — do not infer, "
    "estimate, or hallucinate values they didn't mention."
)


def build_event_extraction_prompt(
    module_name: str,
    relevant_snippet: str,
    conversation: Conversation,
    conversation_date: datetime,
    user_timezone: str,
    workout_state_text: Optional[str] = None,
    user_body_weight_kg: Optional[float] = None,
) -> tuple[list[dict], type]:
    """Build the messages and response model for per-module event extraction.

    For workout mode + training module, uses workout_state_text instead of
    the transcript snippet.

    ``user_body_weight_kg`` is the user's most recent logged body weight,
    if available. Threaded into the training-module prompt so bodyweight
    exercises (push-ups, pull-ups, dips, etc.) get weight_kg populated
    rather than left null.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    module = registry.get(module_name)
    llm_schema = module.llm_response_schema
    schema_json = llm_schema.model_json_schema()

    # Determine the source context
    is_workout_training = (
        conversation.mode == ConversationMode.WORKOUT
        and module_name == "training"
        and workout_state_text
    )
    is_training_module = module_name == "training"

    user_parts = []

    # Source data
    if is_workout_training:
        user_parts.append(
            "SOURCE: Workout State Summary (structured exercise data from the session)\n"
            f"\n{workout_state_text}\n"
        )
        source_instruction = (
            "Extract training events from this workout state summary. "
            "The data is already structured — convert it into the event schema."
        )
    else:
        user_parts.append(
            f"SOURCE: Conversation transcript snippet for {module_name}\n"
            f"\n{relevant_snippet}\n"
        )
        source_instruction = (
            f"Extract all {module_name} events from this conversation snippet."
        )

    # Metadata
    user_parts.append(
        f"\nCONVERSATION DATE: {conversation_date.isoformat()}"
        f"\nUSER TIMEZONE: {user_timezone}"
    )

    # User body weight (training module only — used for bodyweight-exercise weight_kg)
    if is_training_module:
        if user_body_weight_kg is not None:
            user_parts.append(
                f"\nUSER BODY WEIGHT: {user_body_weight_kg:.1f} kg "
                "(use this value for weight_kg on bodyweight exercises)"
            )
        else:
            user_parts.append(
                "\nUSER BODY WEIGHT: not on file (leave weight_kg null on "
                "bodyweight exercises — do not fabricate)"
            )

    # Schema
    user_parts.append(f"\nEVENT SCHEMA:\n{_format_schema(schema_json)}")

    # Training-specific instructions (discriminated union + carry-forward + bodyweight)
    if is_training_module:
        body_weight_clause = (
            f"the user's body weight ({user_body_weight_kg:.1f} kg)"
            if user_body_weight_kg is not None
            else "null (the user has not logged a body weight; do not fabricate)"
        )
        training_instructions = f"""
TRAINING IS A DISCRIMINATED UNION. Follow these rules in order:

1. CHOOSE training_type FIRST based on what the user did:
   - "strength"       : sets-and-reps work — bench press, squat, deadlift, push-up, pull-up, rows, curls, planks, etc.
   - "cardio"         : running, cycling, swimming, walking, treadmill, rowing, jump rope, hiking, elliptical, stair climber, etc.
   - "sport_specific" : basketball / soccer / tennis / climbing / martial-arts / boxing / golf — practice / game / drills
   - "mobility"       : yoga, stretching, foam rolling, physical therapy, massage

2. POPULATE ONLY THE MATCHING data block:
   - strength       → strength_data with exercises[].sets[]
   - cardio         → cardio_data with segments[] (and intervals[] if interval work)
   - sport_specific → sport_specific_data with drills[]
   - mobility       → mobility_data with focus_areas[]
   Leave the OTHER three *_data blocks as null.

3. ONE SESSION CAN HAVE MULTIPLE TYPES. If the user did warm-up cardio,
   then strength, then cool-down stretching, emit THREE events — one per
   training_type — with the same event_date.

WEIGHT CARRY-FORWARD (strength only):
- When the user reports a set without restating the weight, INHERIT the most
  recent prior set's weight_kg / weight_lbs / equipment for the SAME exercise.
- "Set 1, 8 reps at 80 kilos" → set_1: {{reps: 8, weight_kg: 80}}
  "Set 2, 8 reps"             → set_2: {{reps: 8, weight_kg: 80}}  (carried forward)
  "Set 3, 7 reps at 75"       → set_3: {{reps: 7, weight_kg: 75}}  (explicit override)
- Same rule applies if the workout state summary shows weight on early sets
  but not later ones.

BODYWEIGHT EXERCISES (push-up, pull-up, dip, body squat, lunge, sit-up, plank, etc.):
- Set equipment="bodyweight"
- Set weight_kg = {body_weight_clause}
- Set weight_lbs to the equivalent if you use it
- Reps still log normally

EXAMPLES:

Cardio only:
  User: "Did 20 minutes on the treadmill walking, covered 1.5 km."
  → 1 event: training_type="cardio", cardio_data={{segments: [{{activity: "walking", duration_seconds: 1200, distance_km: 1.5}}]}}, strength_data=null, sport_specific_data=null, mobility_data=null

Strength with carry-forward:
  User: "Bench press: set 1, 8 reps at 80 kilos. Set 2, 8 reps. Set 3, 7 reps."
  → 1 event: training_type="strength", strength_data={{exercises: [{{exercise_name: "Bench Press", equipment: "barbell",
       sets: [{{set_number: 1, reps: 8, weight_kg: 80}}, {{set_number: 2, reps: 8, weight_kg: 80}}, {{set_number: 3, reps: 7, weight_kg: 80}}]}}]}}, others null

Bodyweight (with body weight on file):
  User: "3 sets of 25 push-ups."
  → 1 event: training_type="strength", strength_data={{exercises: [{{exercise_name: "Push Up", equipment: "bodyweight",
       sets: [{{set_number: 1, reps: 25, weight_kg: <user body weight>}}, ...]}}]}}, others null

Mobility only:
  User: "Did 15 minutes of yoga focused on hips."
  → 1 event: training_type="mobility", mobility_data={{activity_type: "yoga", focus_areas: [{{area: "hips", activity_type: "yoga", duration_seconds: 900}}]}}, others null

Mixed session:
  User: "10 minute warm-up jog, then squats 3x5 at 100kg, then 5 minutes of foam rolling."
  → 3 events (cardio + strength + mobility), all sharing event_date.

EXERCISE NAMING:
- Use the most common gym name in title case (e.g., "Bench Press" not
  "flat bench press" or "barbell bench"; "Push Up" not "pushup").
"""
    else:
        training_instructions = ""

    # Instructions
    user_parts.append(f"""
INSTRUCTIONS:
{source_instruction}{training_instructions}

Return each event as a structured object matching the schema above.

Rules:
- If the user mentioned multiple events for this module (e.g., two meals,
  two supplements), return multiple objects in the events array
- Set event_date based on what the user said relative to the conversation
  date ({conversation_date.strftime('%Y-%m-%d')}, timezone: {user_timezone})
  - "I had breakfast this morning" → today's date, morning time
  - "Yesterday I went for a run" → yesterday's date
  - If no time specified, use the conversation date/time
- Do not extract duplicate events — if the user mentioned the same thing
  twice, extract it once
- Only extract data the user explicitly stated — do not infer or estimate
  values they didn't mention. Leave fields as null if not mentioned.
  (Exception: weight carry-forward and bodyweight rules above for the
  training module — those are explicit overrides.)
- If nothing extractable is found, return an empty events array""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    # Dynamically create a typed wrapper model for this module's schema
    # so OpenAI structured output gets explicit types (not dict[str, Any])
    response_model = _make_extraction_response_model(llm_schema)
    return messages, response_model


def _format_schema(schema: dict[str, Any]) -> str:
    """Format a JSON schema dict into a readable string for the prompt."""
    import json
    # Remove metadata fields that clutter the prompt
    cleaned = {k: v for k, v in schema.items() if k not in ("title", "$defs")}

    # Include definitions if they exist (sub-models, enums)
    if "$defs" in schema:
        cleaned["definitions"] = schema["$defs"]

    return json.dumps(cleaned, indent=2, default=str)
