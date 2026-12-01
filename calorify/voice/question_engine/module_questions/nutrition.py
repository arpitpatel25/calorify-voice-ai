"""
Nutrition module question generation.

Checks meal gaps (breakfast, lunch, dinner, pre/post workout meals,
snacks) against user's usual meal timing and habits from NutritionMemory.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from calorify.voice.question_engine.module_questions import (
    _current_time_minutes,
    _determine_framing,
    _has_event_with_field,
    _parse_time_to_minutes,
)
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)

logger = logging.getLogger(__name__)

# Default meal times (minutes since midnight) if no baseline
_DEFAULT_BREAKFAST = 9 * 60      # 9:00am = 540
_DEFAULT_LUNCH = 13 * 60         # 1:00pm = 780
_DEFAULT_DINNER = 20 * 60        # 8:00pm = 1200
_BUFFER_MINUTES = 60


def check_nutrition_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for nutrition event gaps and return question intents."""
    intents: list[QuestionIntent] = []
    now_min = _current_time_minutes(shared_ctx)

    logger.debug("[NUTRITION-GAP] now_min=%d", now_min)

    # Extract baselines and templates
    meal_timing = None
    templates = None
    if memory:
        baselines = memory.baselines
        if hasattr(baselines, "meal_timing"):
            meal_timing = baselines.meal_timing
        templates = memory.templates if hasattr(memory, "templates") else None

    logger.debug(
        "[NUTRITION-GAP] memory_exists=%s, meal_timing: breakfast_usual=%s, "
        "lunch_usual=%s, dinner_usual=%s",
        memory is not None,
        getattr(meal_timing, "breakfast_usual", None) if meal_timing else None,
        getattr(meal_timing, "lunch_usual", None) if meal_timing else None,
        getattr(meal_timing, "dinner_usual", None) if meal_timing else None,
    )
    logger.debug(
        "[NUTRITION-GAP] templates_exist=%s, template_fields=%s",
        templates is not None,
        [attr for attr in ("usual_breakfast", "usual_lunch", "usual_dinner")
         if templates and hasattr(templates, attr)] if templates else [],
    )

    # --- Breakfast check ---
    usual_breakfast = (
        _parse_time_to_minutes(meal_timing.breakfast_usual)
        if meal_timing and meal_timing.breakfast_usual
        else _DEFAULT_BREAKFAST
    )
    breakfast_event_exists = _has_event_with_field(todays_events, "meal_type", "breakfast")
    logger.debug(
        "[NUTRITION-GAP] breakfast: usual_time=%d, buffer=%d, gate=%d, "
        "now_min=%d, past_gate=%s, event_exists=%s",
        usual_breakfast, _BUFFER_MINUTES, usual_breakfast + _BUFFER_MINUTES,
        now_min, now_min > usual_breakfast + _BUFFER_MINUTES, breakfast_event_exists,
    )
    if now_min > usual_breakfast + _BUFFER_MINUTES:
        if not breakfast_event_exists:
            freq = None
            status = None
            hint = None
            if templates and hasattr(templates, "usual_breakfast"):
                t = templates.usual_breakfast
                freq = t.frequency_14d
                status = t.status.value if t.status and hasattr(t.status, "value") else t.status
                if t.items:
                    hint = ", ".join(
                        getattr(item, "food_name", None) or getattr(item, "name", str(item))
                        for item in t.items[:3]
                    )
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="nutrition",
                data_needed="breakfast",
                reason="Past usual breakfast time and not logged",
                priority_tier=PriorityTier.HIGH,
                framing=_determine_framing(freq, status),
                memory_hint=hint,
            ))

    # --- Lunch check ---
    usual_lunch = (
        _parse_time_to_minutes(meal_timing.lunch_usual)
        if meal_timing and meal_timing.lunch_usual
        else _DEFAULT_LUNCH
    )
    lunch_event_exists = _has_event_with_field(todays_events, "meal_type", "lunch")
    logger.debug(
        "[NUTRITION-GAP] lunch: usual_time=%d, buffer=%d, gate=%d, "
        "now_min=%d, past_gate=%s, event_exists=%s",
        usual_lunch, _BUFFER_MINUTES, usual_lunch + _BUFFER_MINUTES,
        now_min, now_min > usual_lunch + _BUFFER_MINUTES, lunch_event_exists,
    )
    if now_min > usual_lunch + _BUFFER_MINUTES:
        if not lunch_event_exists:
            freq = None
            status = None
            hint = None
            if templates and hasattr(templates, "usual_lunch"):
                t = templates.usual_lunch
                freq = t.frequency_14d
                status = t.status.value if t.status and hasattr(t.status, "value") else t.status
                if t.items:
                    hint = ", ".join(
                        getattr(item, "food_name", None) or getattr(item, "name", str(item))
                        for item in t.items[:3]
                    )
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="nutrition",
                data_needed="lunch",
                reason="Past usual lunch time and not logged",
                priority_tier=PriorityTier.HIGH,
                framing=_determine_framing(freq, status),
                memory_hint=hint,
            ))

    # --- Dinner check ---
    usual_dinner = (
        _parse_time_to_minutes(meal_timing.dinner_usual)
        if meal_timing and meal_timing.dinner_usual
        else _DEFAULT_DINNER
    )
    dinner_event_exists = _has_event_with_field(todays_events, "meal_type", "dinner")
    logger.debug(
        "[NUTRITION-GAP] dinner: usual_time=%d, buffer=%d, gate=%d, "
        "now_min=%d, past_gate=%s, event_exists=%s",
        usual_dinner, _BUFFER_MINUTES, usual_dinner + _BUFFER_MINUTES,
        now_min, now_min > usual_dinner + _BUFFER_MINUTES, dinner_event_exists,
    )
    if now_min > usual_dinner + _BUFFER_MINUTES:
        if not dinner_event_exists:
            freq = None
            status = None
            hint = None
            if templates and hasattr(templates, "usual_dinner"):
                t = templates.usual_dinner
                freq = t.frequency_14d
                status = t.status.value if t.status and hasattr(t.status, "value") else t.status
                if t.items:
                    hint = ", ".join(
                        getattr(item, "food_name", None) or getattr(item, "name", str(item))
                        for item in t.items[:3]
                    )
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="nutrition",
                data_needed="dinner",
                reason="Past usual dinner time and not logged",
                priority_tier=PriorityTier.HIGH,
                framing=_determine_framing(freq, status),
                memory_hint=hint,
            ))

    # --- Pre-workout check ---
    # Training logged today + no pre_workout meal
    has_training = _has_training_today(shared_ctx)
    pre_workout_exists = _has_event_with_field(todays_events, "meal_type", "pre_workout")
    logger.debug(
        "[NUTRITION-GAP] pre_workout: has_training=%s, pre_workout_event_exists=%s, "
        "will_ask=%s",
        has_training, pre_workout_exists, has_training and not pre_workout_exists,
    )
    if has_training and not pre_workout_exists:
        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="nutrition",
            data_needed="pre_workout_meal",
            reason="Training logged today but no pre-workout meal",
            priority_tier=PriorityTier.MEDIUM,
            framing=IntentFraming.OPEN_ENDED,
        ))

    # --- Post-workout check ---
    # Workout ended >60min ago + no post_workout meal
    post_workout_exists = _has_event_with_field(todays_events, "meal_type", "post_workout")
    recent_workout = shared_ctx.recent_workout
    workout_minutes_ago = (
        recent_workout.minutes_ago
        if recent_workout and recent_workout.minutes_ago is not None
        else None
    )
    logger.debug(
        "[NUTRITION-GAP] post_workout: recent_workout_exists=%s, "
        "workout_minutes_ago=%s, post_workout_event_exists=%s, "
        "will_ask=%s",
        recent_workout is not None,
        workout_minutes_ago,
        post_workout_exists,
        (workout_minutes_ago is not None and workout_minutes_ago > 60
         and not post_workout_exists),
    )
    if (
        recent_workout
        and workout_minutes_ago is not None
        and workout_minutes_ago > 60
        and not post_workout_exists
    ):
        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="nutrition",
            data_needed="post_workout_meal",
            reason="Workout ended >60min ago and no post-workout meal logged",
            priority_tier=PriorityTier.HIGH,
            framing=IntentFraming.OPEN_ENDED,
        ))

    # --- Snacks check ---
    # Evening (18:00+) + total calories low vs baseline
    # Skip for new users — not enough data to judge calorie patterns
    if (
        now_min >= 18 * 60
        and shared_ctx.user_profile.data_history_depth != "new"
    ):
        if not _has_event_with_field(todays_events, "meal_type", "snack"):
            # Only add if we have some calorie data to judge against
            total_today = sum(
                evt.get("total_calories", 0) or 0 for evt in todays_events
            )
            if total_today > 0 and total_today < 1200:  # Very low calorie day
                intents.append(QuestionIntent(
                    source=IntentSource.EVENT_GAP,
                    module="nutrition",
                    data_needed="snacks",
                    reason="Evening with low calorie total, no snacks logged",
                    priority_tier=PriorityTier.LOW,
                    framing=IntentFraming.OPEN_ENDED,
                ))

    return intents


def _has_training_today(shared_ctx: Any) -> bool:
    """Check if training was logged today via events summary."""
    return "training" in shared_ctx.events_summary.today_modules_logged
