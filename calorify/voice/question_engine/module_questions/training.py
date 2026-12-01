"""
Training module question generation.

4-tier logic for detecting training gaps:

Tier 1: Templates exist for today
    → Match logged events to templates by training_type + time proximity.
    → Ask about unlogged templates after their typical_time_of_day + 2hr.

Tier 2: Templates exist for other days but NOT today
    → Treat as rest day. Ask a low-priority rest day confirmation after 5pm.

Tier 3a: No templates, last trained ≤ 4 days ago
    → Use last training day's event timestamps as proxy schedule.
    → Ask after proxy_time + 2hr.

Tier 3b: No templates, last trained > 4 days ago OR never
    → One generic question after 5pm.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.voice.question_engine.module_questions import (
    _parse_time_to_minutes,
)
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)

logger = logging.getLogger(__name__)

# 2-hour buffer in minutes before asking about a template
_BUFFER_MINUTES = 120

# Default evening gate for generic / rest day questions (5pm)
_EVENING_GATE_MINUTES = 17 * 60


def check_training_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for training event gaps using 4-tier logic."""
    now_min = shared_ctx.time_session.minutes_since_midnight
    day_name = shared_ctx.time_session.day_name.lower()

    logger.debug("[TRAINING-GAP] now_min=%d, day_name=%s", now_min, day_name)

    # Determine if user has any templates at all, and today's templates
    today_templates: list[Any] = []
    has_any_templates = False

    if memory and hasattr(memory, "templates"):
        templates = memory.templates
        today_templates = getattr(templates, day_name, [])
        for d in ("monday", "tuesday", "wednesday", "thursday",
                   "friday", "saturday", "sunday"):
            if getattr(templates, d, []):
                has_any_templates = True
                break

    logger.debug(
        "[TRAINING-GAP] memory_exists=%s, has_any_templates=%s, "
        "today_templates_exist=%s, today_template_names=%s",
        memory is not None,
        has_any_templates,
        bool(today_templates),
        [getattr(t, "name", "?") for t in today_templates] if today_templates else [],
    )

    # --- Tier 1: Templates exist for today ---
    if today_templates:
        logger.debug("[TRAINING-GAP] selected tier=1 (templates exist for today)")
        return _tier1_template_check(today_templates, todays_events, now_min, day_name)

    # --- Tier 2: Templates exist but not for today (rest day) ---
    if has_any_templates:
        logger.debug("[TRAINING-GAP] selected tier=2 (rest day — templates exist but not for today)")
        return _tier2_rest_day_check(now_min, day_name)

    # --- Tier 3: No templates at all ---
    logger.debug("[TRAINING-GAP] selected tier=3 (no templates at all)")
    return _tier3_no_templates(shared_ctx, now_min)


# -----------------------------------------------------------------------
# Tier 1 — Templates exist for today
# -----------------------------------------------------------------------


def _tier1_template_check(
    today_templates: list[Any],
    todays_events: list[dict[str, Any]],
    now_min: int,
    day_name: str,
) -> list[QuestionIntent]:
    """Match logged events to templates, ask about unlogged ones past their time gate."""
    unmatched = _find_unmatched_templates(today_templates, todays_events)
    intents: list[QuestionIntent] = []

    logger.debug(
        "[TRAINING-GAP] tier1: today_templates=%d, today_events=%d, unmatched=%d, "
        "unmatched_names=%s",
        len(today_templates),
        len(todays_events),
        len(unmatched),
        [getattr(t, "name", "?") for t in unmatched],
    )

    for tmpl in unmatched:
        if not tmpl.name:
            continue

        # Per-template time gate
        tmpl_time = _parse_time_to_minutes(tmpl.typical_time_of_day)
        if tmpl_time is not None:
            gate = tmpl_time + _BUFFER_MINUTES
            passed = now_min >= gate
            logger.debug(
                "[TRAINING-GAP] tier1 time-gate for '%s': tmpl_time=%d, "
                "buffer=%d, gate=%d, now_min=%d, passed=%s",
                tmpl.name, tmpl_time, _BUFFER_MINUTES, gate, now_min, passed,
            )
            if not passed:
                continue  # Too early to ask about this template
        else:
            passed = now_min >= 12 * 60
            logger.debug(
                "[TRAINING-GAP] tier1 time-gate for '%s': no typical_time, "
                "fallback noon gate=720, now_min=%d, passed=%s",
                tmpl.name, now_min, passed,
            )
            # No typical time set — fall back to noon gate
            if not passed:
                continue

        freq = tmpl.frequency_14d
        status = _get_status_str(tmpl)

        framing = (
            IntentFraming.CONFIRMATION
            if freq and freq >= 10 and status in ("established", None)
            else IntentFraming.OPEN_ENDED
        )

        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="training",
            data_needed="todays_workout",
            reason=f"Usual {day_name} workout ({tmpl.name}) not logged",
            priority_tier=PriorityTier.HIGH,
            framing=framing,
            memory_hint=tmpl.name,
            context={"workout_name": tmpl.name},
        ))

    return intents


def _find_unmatched_templates(
    templates: list[Any],
    todays_events: list[dict[str, Any]],
) -> list[Any]:
    """Find templates that don't have a matching logged event.

    Matches by training_type + time proximity to typical_time_of_day.
    """
    if not todays_events:
        logger.debug("[TRAINING-GAP] _find_unmatched: no events, all templates unmatched")
        return list(templates)

    matched_indices: set[int] = set()

    for evt in todays_events:
        evt_type = evt.get("training_type")
        evt_time = _event_time_minutes(evt)
        logger.debug(
            "[TRAINING-GAP] _find_unmatched: matching event type=%s time=%s against %d templates",
            evt_type, evt_time, len(templates),
        )

        best_idx: Optional[int] = None
        best_dist = float("inf")

        for i, tmpl in enumerate(templates):
            if i in matched_indices:
                continue

            tmpl_type = (
                tmpl.training_type.value
                if tmpl.training_type and hasattr(tmpl.training_type, "value")
                else tmpl.training_type
            )
            if tmpl_type != evt_type:
                continue

            # If both have times, use proximity; otherwise accept type match
            tmpl_time = _parse_time_to_minutes(tmpl.typical_time_of_day)
            if tmpl_time is not None and evt_time is not None:
                dist = abs(evt_time - tmpl_time)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = i
            elif best_idx is None:
                # Type matches but no time to compare — tentative match
                best_idx = i

        if best_idx is not None:
            matched_indices.add(best_idx)

    return [t for i, t in enumerate(templates) if i not in matched_indices]


# -----------------------------------------------------------------------
# Tier 2 — Rest day confirmation
# -----------------------------------------------------------------------


def _tier2_rest_day_check(now_min: int, day_name: str) -> list[QuestionIntent]:
    """Ask a rest day confirmation after 5pm."""
    if now_min < _EVENING_GATE_MINUTES:
        return []

    return [QuestionIntent(
        source=IntentSource.EVENT_GAP,
        module="training",
        data_needed="rest_day_confirmation",
        reason=f"No training template for {day_name}, but user has templates for other days",
        priority_tier=PriorityTier.LOW,
        framing=IntentFraming.CONFIRMATION,
        memory_hint="rest day",
    )]


# -----------------------------------------------------------------------
# Tier 3 — No templates at all
# -----------------------------------------------------------------------


def _tier3_no_templates(shared_ctx: Any, now_min: int) -> list[QuestionIntent]:
    """Handle users with no training templates.

    3a: Last trained ≤ 4 days ago → use last day's timestamps as proxy.
    3b: Last trained > 4 days ago or never → generic question after 5pm.
    """
    last_training_events = _fetch_last_training_day_events(shared_ctx)

    if last_training_events is not None:
        days_ago = last_training_events["days_ago"]

        if days_ago <= 4:
            # Tier 3a: use proxy schedule
            return _tier3a_proxy_schedule(
                last_training_events["events"], now_min, days_ago
            )

    # Tier 3b: generic evening question
    if now_min < _EVENING_GATE_MINUTES:
        return []

    return [QuestionIntent(
        source=IntentSource.EVENT_GAP,
        module="training",
        data_needed="any_training",
        reason="No training templates and no recent training history",
        priority_tier=PriorityTier.LOW,
        framing=IntentFraming.OPEN_ENDED,
    )]


def _tier3a_proxy_schedule(
    last_day_events: list[dict[str, Any]],
    now_min: int,
    days_ago: int,
) -> list[QuestionIntent]:
    """Use last training day's event times as a proxy schedule."""
    intents: list[QuestionIntent] = []

    for evt in last_day_events:
        evt_time = _event_time_minutes(evt)
        if evt_time is not None:
            if now_min < evt_time + _BUFFER_MINUTES:
                continue  # Too early based on proxy timing

        # If event has no time, fall back to evening gate
        elif now_min < _EVENING_GATE_MINUTES:
            continue

        evt_type = evt.get("training_type", "workout")
        evt_name = evt.get("training_name") or evt.get("name") or evt_type

        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="training",
            data_needed="any_training",
            reason=f"No templates, but user trained {days_ago} day(s) ago ({evt_name})",
            priority_tier=PriorityTier.MEDIUM,
            framing=IntentFraming.OPEN_ENDED,
        ))

    # If no time-eligible events produced intents, return nothing
    return intents


# -----------------------------------------------------------------------
# DB query for Tier 3
# -----------------------------------------------------------------------


def _fetch_last_training_day_events(shared_ctx: Any) -> Optional[dict[str, Any]]:
    """Fetch all training events from the user's last training day.

    Returns {"days_ago": int, "events": list[dict]} or None if no history.
    Uses the DB handle from shared context — only called when no templates exist.
    """
    db = shared_ctx.db
    user_id = shared_ctx.user_id
    if db is None or not user_id:
        return None

    try:
        # Find the most recent training event
        last_event = db["TrainingEvent"].find_one(
            {"user_id": user_id},
            sort=[("event_date", -1)],
        )
        if not last_event:
            return None

        last_date = last_event.get("event_date")
        if not last_date or not hasattr(last_date, "date"):
            return None

        last_day = last_date.date()
        now = datetime.now(timezone.utc)
        days_ago = (now.date() - last_day).days

        if days_ago == 0:
            # Last training was today — this shouldn't happen in Tier 3
            # (Tier 1/2 would have handled it), but be safe
            return None

        # Fetch all events from that day
        from datetime import timedelta
        day_start = datetime.combine(last_day, datetime.min.time()).replace(
            tzinfo=timezone.utc
        )
        day_end = day_start + timedelta(days=1)

        events = list(
            db["TrainingEvent"].find({
                "user_id": user_id,
                "event_date": {"$gte": day_start, "$lt": day_end},
            }).sort("event_date", 1)
        )

        return {"days_ago": days_ago, "events": events}

    except Exception:
        logger.warning("Failed to fetch last training day events", exc_info=True)
        return None


# -----------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------



def _event_time_minutes(evt: dict[str, Any]) -> Optional[int]:
    """Extract minutes since midnight from an event's event_date."""
    evt_date = evt.get("event_date")
    if evt_date and hasattr(evt_date, "hour"):
        return evt_date.hour * 60 + evt_date.minute
    return None


def _get_status_str(tmpl: Any) -> Optional[str]:
    """Extract status as a plain string from a template."""
    status = tmpl.status
    if status and hasattr(status, "value"):
        return status.value
    return status
