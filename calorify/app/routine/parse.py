"""
Routine Parser — LLM-powered parsing of free-text exercise targets into structured RoutineStep fields.

Used when creating routines: user types exercise name + target text (e.g. "4x8-12 @ 80kg, 2 min rest"),
LLM extracts into structured fields (sets, reps, weight, rest_between_sets, etc.).

Handles all exercise types: strength, cardio, swimming, yoga, sports — the LLM figures out
which fields apply based on the exercise name and target description.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from calorify.core.llm import get_llm_provider

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class ExerciseInput(BaseModel):
    """Raw exercise input from the user."""

    exercise_name: str = Field(..., description="Name of the exercise")
    target: str = Field(..., description="Free-text target description, e.g. '4x8-12 @ 80kg, 2 min rest' or '10km at 5:30/km'")
    notes: Optional[str] = Field(None, description="Optional notes")


class ParsedStep(BaseModel):
    """LLM-parsed structured exercise step."""

    exercise_name: str = Field(..., description="Cleaned exercise name in standard form")
    sets: Optional[int] = Field(None, description="Number of sets/rounds. Only for exercises with multiple sets.")
    reps: Optional[str] = Field(None, description="Rep target as string: '8', '8-12', 'to failure', 'AMRAP'")
    weight: Optional[str] = Field(None, description="Weight target: '80kg', '80-90kg', 'bodyweight', 'light band'")
    duration: Optional[str] = Field(None, description="Duration: '5 min', '30s', '45 min'. For timed exercises.")
    distance: Optional[str] = Field(None, description="Distance: '400m', '5km', '1 mile'. For cardio/running/swimming.")
    pace: Optional[str] = Field(None, description="Pace: '4:30/km', '1:45/100m', 'easy', 'race pace'")
    rest_between_sets: Optional[str] = Field(None, description="Rest between sets: '90s', '2 min'")
    rest_after_exercise: Optional[str] = Field(None, description="Rest after all sets before next exercise: '2 min'")
    intensity: Optional[str] = Field(None, description="Intensity level: 'easy', 'moderate', 'hard', 'max effort'")
    notes: Optional[str] = Field(None, description="Any coaching notes or cues from the target text")


class ParsedRoutineResponse(BaseModel):
    """LLM response containing all parsed steps."""

    steps: List[ParsedStep] = Field(..., description="Parsed exercise steps in order")


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------


ROUTINE_PARSE_PROMPT = """You are parsing exercise descriptions into structured workout data.

For each exercise, extract the relevant fields from the target text. Only populate fields that are explicitly mentioned or clearly implied. Leave everything else as null.

RULES:
- "sets" must be an integer (number of sets/rounds). If not mentioned, null.
- "reps" is a string — can be "8", "8-12", "to failure", "AMRAP", "21-15-9", "12 each leg"
- "weight" is a string — can be "80kg", "80-90kg", "bodyweight", "bodyweight + 10kg", "light band"
- "duration" is for timed exercises — "45 min", "30s hold", "5 min"
- "distance" is for cardio — "5km", "400m", "1 mile", "800m"
- "pace" is for running/swimming — "5:30/km", "1:45/100m", "easy pace", "race pace"
- "rest_between_sets" is rest between sets of the SAME exercise — "90s", "2 min"
- "rest_after_exercise" is rest AFTER finishing all sets, before the next exercise
- "intensity" — only if explicitly stated: "easy", "moderate", "hard", "max effort"
- "notes" — any coaching cues, form reminders, or context from the target text
- Clean up the exercise_name to standard form: "bench press" → "Bench Press", "ohp" → "Overhead Press", "rdl" → "Romanian Deadlift", "bb rows" → "Barbell Rows"

EXAMPLES:

Input: exercise_name="bench press", target="4x8-12 @ 80-90kg, 2 min rest"
Output: exercise_name="Bench Press", sets=4, reps="8-12", weight="80-90kg", rest_between_sets="2 min"

Input: exercise_name="running", target="10km at 5:30/km pace"
Output: exercise_name="Running", distance="10km", pace="5:30/km"

Input: exercise_name="plank", target="3x60 seconds"
Output: exercise_name="Plank", sets=3, duration="60 seconds"

Input: exercise_name="swimming", target="800m freestyle, 30 min, easy"
Output: exercise_name="Swimming (Freestyle)", distance="800m", duration="30 min", intensity="easy"

Input: exercise_name="squats", target="5x5 @ 100kg, 3 min rest, ATG"
Output: exercise_name="Squats", sets=5, reps="5", weight="100kg", rest_between_sets="3 min", notes="ATG (ass to grass)"

Input: exercise_name="sprint intervals", target="6x400m at 4:00/km, 90s rest"
Output: exercise_name="Sprint Intervals", sets=6, distance="400m", pace="4:00/km", rest_between_sets="90s"

Input: exercise_name="yoga", target="45 min session"
Output: exercise_name="Yoga", duration="45 min"

Now parse the following exercises:
"""


# ---------------------------------------------------------------------------
# Parse function
# ---------------------------------------------------------------------------


def parse_exercises(exercises: list[ExerciseInput]) -> list[dict[str, Any]]:
    """Parse a list of free-text exercise inputs into structured RoutineStep fields.

    Args:
        exercises: List of ExerciseInput with exercise_name, target, and optional notes.

    Returns:
        List of dicts matching RoutineStep schema fields, with step_id and order added.
    """
    if not exercises:
        return []

    llm = get_llm_provider("openai")

    # Build the exercise list for the prompt
    exercise_lines = []
    for i, ex in enumerate(exercises):
        line = f'{i + 1}. exercise_name="{ex.exercise_name}", target="{ex.target}"'
        if ex.notes:
            line += f', notes="{ex.notes}"'
        exercise_lines.append(line)

    user_message = ROUTINE_PARSE_PROMPT + "\n".join(exercise_lines)

    messages = [
        {"role": "system", "content": "You are a fitness expert who parses exercise descriptions into structured data."},
        {"role": "user", "content": user_message},
    ]

    try:
        result = llm.complete_structured(
            messages=messages,
            response_model=ParsedRoutineResponse,
        )

        # Handle both dict and Pydantic model
        if isinstance(result, dict):
            steps = result.get("steps", [])
        else:
            steps = result.steps if hasattr(result, "steps") else []

        # Convert to dicts and add step_id + order
        parsed = []
        for i, step in enumerate(steps):
            step_dict = step.model_dump() if hasattr(step, "model_dump") else (step if isinstance(step, dict) else {})

            # Add step_id and order
            step_dict["step_id"] = uuid.uuid4().hex[:8]
            step_dict["order"] = i

            # Merge user's notes with any LLM-extracted notes (avoid duplicates)
            original_notes = exercises[i].notes if i < len(exercises) else None
            llm_notes = step_dict.get("notes")
            if original_notes and llm_notes:
                # Only append LLM notes if they're different from user's notes
                if original_notes.lower().strip() not in llm_notes.lower().strip() and \
                   llm_notes.lower().strip() not in original_notes.lower().strip():
                    step_dict["notes"] = f"{original_notes}. {llm_notes}"
                else:
                    step_dict["notes"] = llm_notes if len(llm_notes) > len(original_notes) else original_notes
            elif original_notes:
                step_dict["notes"] = original_notes

            # Remove None values for cleaner output
            step_dict = {k: v for k, v in step_dict.items() if v is not None}

            parsed.append(step_dict)

        logger.info("[ROUTINE-PARSE] Parsed %d exercises successfully", len(parsed))
        return parsed

    except Exception as exc:
        logger.error("[ROUTINE-PARSE] LLM parsing failed: %s", exc)
        # Fallback: return basic structure with exercise name and target as reps
        fallback = []
        for i, ex in enumerate(exercises):
            fallback.append({
                "step_id": uuid.uuid4().hex[:8],
                "exercise_name": ex.exercise_name,
                "order": i,
                "reps": ex.target,  # store raw target in reps as fallback
                "notes": ex.notes,
            })
        return fallback
