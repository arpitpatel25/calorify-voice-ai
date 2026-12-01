"""
Workout Summary Generator — creates a structured summary from
extracted TrainingEvents after a workout session.

This is deterministic (code-based, no LLM). It reads the TrainingEvents
stored by Flow 1 and computes aggregates, set breakdowns, and optional
comparison to the previous session with the same routine.

The summary is stored in the Conversation document as `workout_summary`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Summary Schema
# ---------------------------------------------------------------------------


class SetSummary(BaseModel):
    """One set within an exercise."""

    set_number: int
    reps: Optional[int] = None
    weight: Optional[str] = None
    duration_seconds: Optional[float] = None
    distance: Optional[str] = None
    rpe: Optional[float] = None


class ExerciseSummary(BaseModel):
    """Summary of one exercise in the workout."""

    exercise_name: str
    canonical_exercise: Optional[str] = None
    sets: list[SetSummary] = Field(default_factory=list)
    status: str = "completed"  # "completed", "partial", "skipped"
    is_planned: bool = True
    duration_minutes: Optional[float] = None
    notes: Optional[str] = None


class WorkoutComparison(BaseModel):
    """Comparison with the previous session of the same routine."""

    previous_date: datetime
    previous_conversation_id: str
    volume_change_pct: Optional[float] = None
    exercises_in_common: int = 0
    notable_changes: list[str] = Field(default_factory=list)


class WorkoutSummary(BaseModel):
    """Complete workout session summary."""

    routine_name: Optional[str] = None
    workout_date: datetime
    duration_minutes: float = 0.0
    workout_mode: str = "ambient"

    exercises: list[ExerciseSummary] = Field(default_factory=list)

    # Aggregates
    total_sets: int = 0
    total_reps: int = 0
    total_volume_kg: float = 0.0
    total_exercises: int = 0
    exercises_completed: int = 0
    exercises_skipped: int = 0

    # Comparison
    comparison: Optional[WorkoutComparison] = None

    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------


def generate_workout_summary(
    conversation: Any,
    event_result: Any,
    db: Any,
) -> Optional[WorkoutSummary]:
    """Generate a WorkoutSummary from a completed workout conversation.

    Reads TrainingEvents stored by Flow 1 and the workout state from
    the conversation document to build a structured summary.

    Args:
        conversation: The Conversation document.
        event_result: EventStorageResult from Flow 1.
        db: MongoDB database connection.

    Returns:
        WorkoutSummary if training data exists, None otherwise.
    """
    try:
        user_id = conversation.user_id
        conversation_id = conversation.id

        # Determine workout metadata
        routine_name = None
        workout_mode = "ambient"
        if conversation.workout_state:
            workout_mode = conversation.workout_state.workout_mode.value
            if conversation.workout_state.routine_id:
                routine_name = _get_routine_name(
                    db, conversation.workout_state.routine_id
                )

        workout_date = conversation.started_at or datetime.now(timezone.utc)
        duration_minutes = conversation.duration_minutes or 0.0

        # Primary source is the extracted TrainingEvent (canonical persisted
        # data). workout_state and workout_state_text are fallback paths for
        # sessions where no training events were stored (or legacy data).
        exercises = []
        training_event_emitted = (
            event_result is not None
            and "training" in (event_result.modules_with_events or [])
        )
        if training_event_emitted:
            exercises = _extract_from_training_events(
                db, event_result.event_ids, user_id
            )

        if not exercises and conversation.workout_state and conversation.workout_state.blocks:
            exercises = _extract_from_workout_state(conversation.workout_state)

        if not exercises:
            # Last resort: parse the flat text workout_state_text
            workout_state_text = _get_workout_state_text(db, conversation_id)
            if workout_state_text:
                exercises = _extract_from_workout_state_text(workout_state_text)

        if not exercises:
            logger.info("[WORKOUT-SUMMARY] No exercise data found")
            return None

        # Calculate aggregates
        total_sets = 0
        total_reps = 0
        total_volume_kg = 0.0
        exercises_completed = 0
        exercises_skipped = 0

        for ex in exercises:
            if ex.status == "skipped":
                exercises_skipped += 1
                continue
            if ex.status == "completed":
                exercises_completed += 1

            for s in ex.sets:
                total_sets += 1
                if s.reps:
                    total_reps += s.reps
                if s.reps and s.weight:
                    try:
                        weight_val = float(
                            s.weight.replace("kg", "").replace("lbs", "").strip()
                        )
                        total_volume_kg += s.reps * weight_val
                    except (ValueError, AttributeError):
                        pass

        # Build comparison with previous session
        comparison = None
        if routine_name:
            comparison = _build_comparison(
                db, user_id, routine_name, conversation_id,
                total_volume_kg, exercises,
            )

        summary = WorkoutSummary(
            routine_name=routine_name,
            workout_date=workout_date,
            duration_minutes=duration_minutes,
            workout_mode=workout_mode,
            exercises=exercises,
            total_sets=total_sets,
            total_reps=total_reps,
            total_volume_kg=round(total_volume_kg, 1),
            total_exercises=len(exercises),
            exercises_completed=exercises_completed,
            exercises_skipped=exercises_skipped,
            comparison=comparison,
        )

        # Save to conversation document
        _save_summary(db, conversation_id, summary)

        logger.info(
            "[WORKOUT-SUMMARY] Generated: %d exercises, %d sets, %.0fkg volume",
            len(exercises),
            total_sets,
            total_volume_kg,
        )

        return summary

    except Exception:
        logger.exception("[WORKOUT-SUMMARY] Failed to generate summary")
        return None


# ---------------------------------------------------------------------------
# Data Extraction
# ---------------------------------------------------------------------------


def _extract_from_workout_state(workout_state: Any) -> list[ExerciseSummary]:
    """Extract exercise summaries from the live WorkoutState."""
    exercises = []

    for block in workout_state.blocks:
        for ex in block.exercises:
            sets = []
            for i, entry in enumerate(ex.entries):
                weight_str = None
                if entry.weight:
                    weight_str = entry.weight

                sets.append(SetSummary(
                    set_number=i + 1,
                    reps=entry.reps,
                    weight=weight_str,
                    duration_seconds=entry.duration_seconds,
                    distance=entry.distance,
                    rpe=entry.rpe,
                ))

            status = "completed"
            if ex.skipped:
                status = "skipped"
            elif hasattr(ex, 'status'):
                status_val = ex.status.value if hasattr(ex.status, 'value') else str(ex.status)
                if status_val == "in_progress":
                    status = "partial"
                elif status_val == "skipped":
                    status = "skipped"
                elif status_val == "completed":
                    status = "completed"
                else:
                    status = "partial"

            exercises.append(ExerciseSummary(
                exercise_name=ex.name,
                sets=sets,
                status=status,
                is_planned=ex.is_planned,
                notes=ex.notes,
            ))

    return exercises


def _extract_from_training_events(
    db: Any,
    event_ids: list[str],
    user_id: str,
) -> list[ExerciseSummary]:
    """Extract exercise summaries from stored TrainingEvents."""
    from bson import ObjectId

    exercises = []

    try:
        training_events = list(db["TrainingEvent"].find({
            "_id": {"$in": [ObjectId(eid) for eid in event_ids if eid]},
            "user_id": user_id,
            "module": "training",
        }))
    except Exception:
        logger.debug("[WORKOUT-SUMMARY] Could not fetch TrainingEvents")
        return exercises

    for event in training_events:
        strength_data = event.get("strength_data")
        if strength_data and isinstance(strength_data, dict):
            for ex_data in strength_data.get("exercises", []):
                sets = []
                for i, set_data in enumerate(ex_data.get("sets", [])):
                    weight_str = None
                    if set_data.get("weight_kg"):
                        weight_str = f"{set_data['weight_kg']}kg"
                    elif set_data.get("weight_lbs"):
                        weight_str = f"{set_data['weight_lbs']}lbs"

                    sets.append(SetSummary(
                        set_number=i + 1,
                        reps=set_data.get("reps"),
                        weight=weight_str,
                        duration_seconds=set_data.get("duration_seconds"),
                        rpe=set_data.get("rpe"),
                    ))

                exercises.append(ExerciseSummary(
                    exercise_name=ex_data.get("exercise_name", "Unknown"),
                    sets=sets,
                ))

        cardio_data = event.get("cardio_data")
        if cardio_data and isinstance(cardio_data, dict):
            for seg in cardio_data.get("segments", []):
                duration_min = None
                if seg.get("duration_seconds"):
                    duration_min = seg["duration_seconds"] / 60

                exercises.append(ExerciseSummary(
                    exercise_name=seg.get("activity", "Cardio"),
                    duration_minutes=duration_min,
                    sets=[],
                ))

    return exercises


def _extract_from_workout_state_text(text: str) -> list[ExerciseSummary]:
    """Best-effort parse of workout_state_text into exercise summaries.

    The text follows a structured format like:
    COMPLETED:
      - Treadmill Walk (10 min)
      - Band Pull-Aparts (set 1: 15 reps, set 2: 15 reps)
    """
    import re

    exercises = []
    lines = text.split("\n")

    for line in lines:
        line = line.strip()
        if not line.startswith("- "):
            continue

        entry = line[2:].strip()
        # Parse exercise name and details
        match = re.match(r"^(.+?)\s*\((.+)\)$", entry)
        if match:
            name = match.group(1).strip()
            details = match.group(2).strip()

            sets = []
            # Try to parse set details: "set 1: 8 reps @ 80kg, set 2: 8 reps @ 80kg"
            set_matches = re.findall(
                r"set\s+(\d+):\s*(\d+)\s*reps?(?:\s*@\s*([\d.]+)\s*kg)?",
                details,
                re.IGNORECASE,
            )
            for set_match in set_matches:
                set_num = int(set_match[0])
                reps = int(set_match[1])
                weight = f"{set_match[2]}kg" if set_match[2] else None
                sets.append(SetSummary(
                    set_number=set_num,
                    reps=reps,
                    weight=weight,
                ))

            # Try to parse duration: "10 min" or "5 min"
            duration = None
            dur_match = re.search(r"(\d+)\s*min", details, re.IGNORECASE)
            if dur_match:
                duration = float(dur_match.group(1))

            exercises.append(ExerciseSummary(
                exercise_name=name,
                sets=sets,
                duration_minutes=duration,
            ))
        else:
            # Simple entry without parentheses
            exercises.append(ExerciseSummary(
                exercise_name=entry,
                sets=[],
            ))

    return exercises


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _build_comparison(
    db: Any,
    user_id: str,
    routine_name: str,
    current_conversation_id: str,
    current_volume: float,
    current_exercises: list[ExerciseSummary],
) -> Optional[WorkoutComparison]:
    """Compare with the previous session of the same routine."""
    try:
        # Find the previous conversation with the same routine
        prev = db["Conversation"].find_one(
            {
                "user_id": user_id,
                "_id": {"$ne": current_conversation_id},
                "mode": "workout",
                "workout_summary.routine_name": routine_name,
                "status": "completed",
            },
            sort=[("started_at", -1)],
        )

        if not prev or "workout_summary" not in prev:
            return None

        prev_summary = prev["workout_summary"]
        prev_date = prev.get("started_at", datetime.now(timezone.utc))
        prev_volume = prev_summary.get("total_volume_kg", 0)
        prev_exercises = prev_summary.get("exercises", [])

        # Volume change
        volume_change = None
        if prev_volume > 0:
            volume_change = round(
                ((current_volume - prev_volume) / prev_volume) * 100, 1
            )

        # Exercises in common
        current_names = {ex.exercise_name for ex in current_exercises}
        prev_names = {
            ex.get("exercise_name", "") for ex in prev_exercises
        }
        in_common = len(current_names & prev_names)

        # Notable changes
        changes = []
        if volume_change is not None:
            if volume_change > 0:
                changes.append(f"Volume up {volume_change}%")
            elif volume_change < 0:
                changes.append(f"Volume down {abs(volume_change)}%")

        return WorkoutComparison(
            previous_date=prev_date,
            previous_conversation_id=str(prev.get("_id", "")),
            volume_change_pct=volume_change,
            exercises_in_common=in_common,
            notable_changes=changes,
        )

    except Exception:
        logger.debug("[WORKOUT-SUMMARY] Could not build comparison")
        return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_routine_name(db: Any, routine_id: str) -> Optional[str]:
    """Fetch routine name from the Routine collection."""
    try:
        from bson import ObjectId
        doc = db["Routine"].find_one({"_id": ObjectId(routine_id)})
        if doc:
            return doc.get("name")
    except Exception:
        pass
    return None


def _get_workout_state_text(db: Any, conversation_id: str) -> Optional[str]:
    """Fetch workout_state_text from the conversation document."""
    try:
        doc = db["Conversation"].find_one(
            {"_id": conversation_id},
            {"workout_state_text": 1},
        )
        if doc:
            return doc.get("workout_state_text")
    except Exception:
        pass
    return None


def _save_summary(db: Any, conversation_id: str, summary: WorkoutSummary) -> None:
    """Save the workout summary to the conversation document."""
    try:
        db["Conversation"].update_one(
            {"_id": conversation_id},
            {
                "$set": {
                    "workout_summary": summary.model_dump(),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        logger.info("[WORKOUT-SUMMARY] Saved to conversation %s", conversation_id)
    except Exception:
        logger.exception("[WORKOUT-SUMMARY] Failed to save summary")
