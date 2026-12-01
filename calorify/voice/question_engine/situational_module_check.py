"""
Situational module relevance check -- Phase 2.

Per-module LLM calls that decide, for each situational module (energy, mental
state, recovery, illness, injury, contextual, hunger/satiety, body
composition, menstrual cycle), whether there is something worth asking
the user about right now.

Each module gets its own LLM call with module-specific prompts and focused
context. Calls run in parallel via ThreadPoolExecutor.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field

from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)
from calorify.voice.question_engine.shared_context import format_shared_context_for_prompt


# ---------------------------------------------------------------------------
# Local-timezone helpers
# ---------------------------------------------------------------------------
#
# Every per-event date label below is formatted in the user's local
# timezone. The voice pipeline already stores ``shared_ctx.time_session.date``
# as the user's local today (computed from ``user_profile.timezone``), so
# any comparison between an event's ``event_date`` (UTC in Mongo) and
# ``today_str`` has to convert the event to the same local zone first.


def _shared_ctx_tz(shared_ctx: Any):
    """Return a ``ZoneInfo`` for the user's IANA timezone stored in
    ``shared_ctx.user_profile.timezone``. Falls back to UTC on any error
    (matches the behavior of ``calorify.core.utils._resolve_user_tz``)."""
    from zoneinfo import ZoneInfo

    tz_name: Optional[str] = None
    try:
        tz_name = getattr(shared_ctx.user_profile, "timezone", None)
    except Exception:
        tz_name = None
    try:
        return ZoneInfo(tz_name) if tz_name else ZoneInfo("UTC")
    except Exception:
        return ZoneInfo("UTC")


def _to_local_ymd(value: Any, shared_ctx: Any) -> str:
    """Format ``value`` as ``YYYY-MM-DD`` in the user's local timezone.

    Non-datetime values pass through as ``"unknown"`` to match the
    previous ``hasattr(..., 'strftime')`` fallbacks scattered through
    this file.
    """
    if not isinstance(value, datetime):
        return "unknown"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_shared_ctx_tz(shared_ctx)).strftime("%Y-%m-%d")


def _to_local_ymd_hm(value: Any, shared_ctx: Any) -> str:
    """Same as ``_to_local_ymd`` but includes ``HH:MM``."""
    if not isinstance(value, datetime):
        return "unknown"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_shared_ctx_tz(shared_ctx)).strftime("%Y-%m-%d %H:%M")

logger = logging.getLogger(__name__)

SITUATIONAL_MODULES = [
    "energy",
    "mental_state",
    "recovery",
    "illness",
    "injury",
    # "contextual" — disabled; captured passively, never proactively asked
    "hunger_satiety",
    "body_composition",
    "menstrual_cycle",
]

# Modules handled by code-driven checks first
_CODE_DRIVEN_MODULES = {"illness", "injury"}

_MAX_PARALLEL = 8  # One per module

# Minimum hours between energy readings
_ENERGY_MIN_GAP_HOURS = 3
# Max energy readings per day
_ENERGY_MAX_PER_DAY = 3
# Minutes after training before we ask about energy
_ENERGY_POST_TRAINING_DELAY_MIN = 30

# Mental state: negative moods that warrant follow-up
_NEGATIVE_MOODS = {"anxious", "stressed", "sad", "frustrated", "overwhelmed"}
# Mental state: days of recency for "last reading was positive" skip rule
_MENTAL_STATE_POSITIVE_RECENCY_DAYS = 3
# Mental state: consecutive days of poor sleep to trigger
_MENTAL_STATE_POOR_SLEEP_STREAK = 2
# Mental state: consecutive missed training days to trigger
_MENTAL_STATE_MISSED_TRAINING_DAYS = 2

# Illness: days after resolution to do a final check
_ILLNESS_POST_RESOLVED_DAYS = 3
# Illness: statuses that mean the user is currently ill
_ILLNESS_ACTIVE_STATUSES = {"onset", "active", "worsening"}
# Illness: recovering status
_ILLNESS_RECOVERING_STATUS = "recovering"
# Illness: resolved status
_ILLNESS_RESOLVED_STATUS = "resolved"

# Injury: days after resolution to do a final check (longer than illness — injuries relapse)
_INJURY_POST_RESOLVED_DAYS = 5
# Injury: statuses that mean the injury is actively present
_INJURY_ACTIVE_STATUSES = {"new", "active"}
# Injury: days since last update before we ask about a chronic injury again
_INJURY_CHRONIC_RECHECK_DAYS = 3

# Body Composition: days between weight check nudges
_BODY_COMP_WEIGHT_CHECK_INTERVAL_DAYS = 10

# Hunger/Satiety: minimum events before baseline is established
_HUNGER_BASELINE_MIN_EVENTS = 2
# Hunger/Satiety: hunger level threshold for follow-up
_HUNGER_HIGH_LEVEL = 7
# Hunger/Satiety: consecutive "nothing notable" events before we stop asking
_HUNGER_CONSECUTIVE_CALM_TO_STOP = 2
# Hunger/Satiety: days without any events before we do a periodic re-check
_HUNGER_RECHECK_DAYS = 7

# Recovery: minimum hours between check-ins on the same day
_RECOVERY_MIN_GAP_HOURS = 4
# Recovery: max days since training to still ask about recovery
_RECOVERY_MAX_DAYS_SINCE_TRAINING = 5
# Recovery: DOMS peak window in days after training
_RECOVERY_DOMS_PEAK_DAYS = (2, 3)
# Recovery: high soreness threshold for follow-up
_RECOVERY_HIGH_SORENESS = 7
# Recovery: low readiness threshold for follow-up
_RECOVERY_LOW_READINESS = 3


# ------------------------------------------------------------------
# LLM response model (per-module, single decision)
# ------------------------------------------------------------------


class SituationalModuleDecision(BaseModel):
    should_ask: bool = False
    reason: str = ""
    data_needed: str = ""
    priority_tier: int = 3
    framing: str = "open_ended"
    memory_hint: str = ""


class RecoveryDualDecision(BaseModel):
    """Single LLM call returns separate decisions for check-in vs action.

    Replaces the old two-call approach where both calls saw the same
    prompt and the only differentiation was a ``force_hint`` prefix.
    """

    should_ask_checkin: bool = Field(
        default=False,
        description=(
            "Whether to ask the user about recovery STATUS — how they feel, "
            "soreness level, fatigue, readiness to train."
        ),
    )
    checkin_reason: str = Field(
        default="",
        description="Why we should or shouldn't ask the check-in question.",
    )
    checkin_framing: str = Field(
        default="open_ended",
        description=(
            'How to frame the check-in question: "confirmation", '
            '"open_ended", "status_check", or "follow_up".'
        ),
    )
    checkin_hint: str = Field(
        default="",
        description=(
            "Brief context for the voice AI about why this check-in matters "
            "and what to focus on (muscle groups, intensity, etc.)."
        ),
    )

    should_ask_action: bool = Field(
        default=False,
        description=(
            "Whether to ask the user about recovery ACTIONS — what they did "
            "for recovery (foam rolling, stretching, ice bath, massage, etc.)."
        ),
    )
    action_reason: str = Field(
        default="",
        description="Why we should or shouldn't ask the action question.",
    )
    action_framing: str = Field(
        default="open_ended",
        description=(
            'How to frame the action question: "confirmation", '
            '"open_ended", "status_check", or "follow_up".'
        ),
    )
    action_hint: str = Field(
        default="",
        description=(
            "Brief context for the voice AI about what recovery actions to "
            "ask about (user's routine, common actions after this training type)."
        ),
    )


# ------------------------------------------------------------------
# Main function
# ------------------------------------------------------------------


def check_situational_modules(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check situational modules for relevance. Returns question intents."""
    intents: list[QuestionIntent] = []

    # Code-driven first: active illness/injury -> Tier 1 intents
    # But skip if already asked and answered in a previous call today.
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }

    if shared_ctx.health_status.active_illness and "illness" not in asked_modules_today:
        intents.append(QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="illness",
            data_needed="illness_status_update",
            reason=f"Active illness: {shared_ctx.health_status.active_illness}",
            priority_tier=PriorityTier.CRITICAL,
            framing=IntentFraming.STATUS_CHECK,
        ))

    if shared_ctx.health_status.active_injury and "injury" not in asked_modules_today:
        intents.append(QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="injury",
            data_needed="injury_status_update",
            reason=f"Active injury: {shared_ctx.health_status.active_injury}",
            priority_tier=PriorityTier.CRITICAL,
            framing=IntentFraming.STATUS_CHECK,
        ))

    # Per-module LLM calls in parallel
    try:
        llm_intents = _run_parallel_module_checks(
            module_memories, recent_events, shared_ctx
        )
        # Filter out code-driven illness/injury dupes
        for intent in llm_intents:
            if intent.module in _CODE_DRIVEN_MODULES:
                already = any(i.module == intent.module for i in intents)
                if already:
                    continue
            intents.append(intent)
    except Exception:
        logger.warning(
            "LLM situational checks failed, using code-driven intents only",
            exc_info=True,
        )

    return intents


# ------------------------------------------------------------------
# Parallel per-module LLM evaluation
# ------------------------------------------------------------------


# Module-specific evaluator dispatch. Modules not listed here use the
# generic ``_evaluate_single_module`` path.
_MODULE_EVALUATORS: dict[
    str,
    Callable[
        [dict[Any, Any], dict[str, list[dict[str, Any]]], Any, str],
        Optional[QuestionIntent],
    ],
] = {}  # populated after function definitions below


def _run_parallel_module_checks(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Run per-module checks in parallel. Uses custom evaluators when available."""
    shared_text = format_shared_context_for_prompt(shared_ctx)
    intents: list[QuestionIntent] = []

    with ThreadPoolExecutor(max_workers=_MAX_PARALLEL) as executor:
        futures = {}
        for mod_name in SITUATIONAL_MODULES:
            evaluator = _MODULE_EVALUATORS.get(mod_name, _evaluate_single_module)
            futures[executor.submit(
                evaluator,
                mod_name,
                module_memories,
                recent_events,
                shared_ctx,
                shared_text,
            )] = mod_name

        for future in as_completed(futures):
            mod_name = futures[future]
            try:
                result = future.result()
                # Evaluators can return a single intent or a list
                if result is None:
                    continue
                if isinstance(result, list):
                    intents.extend(result)
                else:
                    intents.append(result)
            except Exception:
                logger.warning(
                    "Situational check failed for module %s", mod_name, exc_info=True
                )

    return intents


def _evaluate_single_module(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Generic evaluator for modules without a custom evaluator."""
    module_data = _build_module_data(
        module_name, module_memories, recent_events, shared_ctx,
    )
    return _call_llm_for_module(module_name, module_data, shared_ctx, shared_text)


# ------------------------------------------------------------------
# Energy-specific evaluator
# ------------------------------------------------------------------


def _evaluate_energy(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Energy module: code-driven hard rules + LLM soft decision."""

    today_str = shared_ctx.time_session.date
    now_hour = shared_ctx.time_session.hour

    # --- Gather today's energy events ---
    all_energy = _find_module_events("energy", recent_events)
    todays_energy = _filter_events_for_date(all_energy, today_str, shared_ctx)

    # --- Hard rule: max 3 readings per day ---
    if len(todays_energy) >= _ENERGY_MAX_PER_DAY:
        logger.debug("Energy: already %d readings today, skipping", len(todays_energy))
        return None

    # --- Gather today's training events ---
    all_training = _find_module_events("training", recent_events)
    todays_training = _filter_events_for_date(
        all_training, today_str, shared_ctx,
    )

    # --- Check post-training mandatory rule ---
    post_training_needed = False
    training_context = ""
    if todays_training:
        last_training = todays_training[0]  # Most recent
        training_time = last_training.get("event_date")
        if training_time and hasattr(training_time, "hour"):
            # Check if there's an energy reading AFTER this training
            has_post_training_reading = False
            for e_evt in todays_energy:
                e_time = e_evt.get("event_date")
                if e_time and hasattr(e_time, "timestamp") or hasattr(e_time, "hour"):
                    if e_time > training_time:
                        has_post_training_reading = True
                        break

            if not has_post_training_reading:
                # Check if enough time has passed since training
                minutes_since = shared_ctx.time_session.minutes_since_midnight - (
                    training_time.hour * 60 + training_time.minute
                )
                if minutes_since >= _ENERGY_POST_TRAINING_DELAY_MIN:
                    post_training_needed = True
                    t_type = last_training.get("training_type") or last_training.get("name") or "training"
                    training_context = (
                        f"User completed {t_type} ~{minutes_since} minutes ago. "
                        f"No energy reading logged after training."
                    )

    # --- Hard rule: minimum gap (unless post-training override) ---
    if todays_energy and not post_training_needed:
        last_energy = todays_energy[0]
        last_time = last_energy.get("event_date")
        if last_time and hasattr(last_time, "hour"):
            minutes_since_last = shared_ctx.time_session.minutes_since_midnight - (
                last_time.hour * 60 + last_time.minute
            )
            if minutes_since_last < _ENERGY_MIN_GAP_HOURS * 60:
                logger.debug(
                    "Energy: last reading %d min ago, min gap %dh, skipping",
                    minutes_since_last, _ENERGY_MIN_GAP_HOURS,
                )
                return None

    # --- Build energy-specific module data with cross-module context ---
    module_data = _build_energy_module_data(
        module_memories, recent_events, todays_energy, todays_training,
        shared_ctx, post_training_needed, training_context,
    )

    # --- LLM call ---
    return _call_llm_for_module(
        "energy", module_data, shared_ctx, shared_text,
        force_priority=PriorityTier.HIGH if post_training_needed else None,
        force_hint=training_context if post_training_needed else None,
    )


def _build_energy_module_data(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    todays_energy: list[dict[str, Any]],
    todays_training: list[dict[str, Any]],
    shared_ctx: Any,
    post_training_needed: bool,
    training_context: str,
) -> str:
    """Build rich context for the energy LLM call, including cross-module data."""
    parts: list[str] = []

    # Energy memory
    mem = _find_module_memory("energy", module_memories)
    if mem:
        notes = getattr(mem, "memory_notes", "")
        if notes:
            parts.append(f"Memory notes: {notes}")
        baselines = getattr(mem, "baselines", None)
        if baselines:
            baseline_str = _format_baselines(baselines)
            if baseline_str:
                parts.append(f"Baselines: {baseline_str}")
    else:
        parts.append("No energy memory available.")

    # Today's energy readings
    if todays_energy:
        parts.append(f"\nToday's energy readings ({len(todays_energy)}/{_ENERGY_MAX_PER_DAY} max):")
        for i, evt in enumerate(todays_energy):
            evt_str = _format_event(evt, "energy", shared_ctx)
            parts.append(f"  {i + 1}. {evt_str}")
        # Highlight last trend
        last_trend = todays_energy[0].get("trend")
        last_level = todays_energy[0].get("energy_level")
        if last_trend:
            parts.append(f"\nLast trend: {last_trend} (level: {last_level})")
    else:
        parts.append("\nNo energy readings today.")

    # Post-training flag
    if post_training_needed:
        parts.append(f"\n** POST-TRAINING CHECK NEEDED: {training_context} **")

    # --- Cross-module context ---
    parts.append("\n--- Cross-Module Context ---")

    # Training today — display times in the user's local clock.
    tz = _shared_ctx_tz(shared_ctx)
    if todays_training:
        parts.append(f"Training today ({len(todays_training)}):")
        for t in todays_training[:3]:
            t_type = t.get("training_type") or t.get("name") or "unknown"
            t_time = t.get("event_date")
            if isinstance(t_time, datetime):
                local_t = t_time if t_time.tzinfo else t_time.replace(
                    tzinfo=timezone.utc,
                )
                t_time_str = (
                    local_t.astimezone(tz).strftime("%I:%M%p")
                    .lower().lstrip("0")
                )
            else:
                t_time_str = "unknown"
            duration = t.get("duration_minutes") or ""
            dur_str = f", {duration}min" if duration else ""
            parts.append(f"  - {t_type} at {t_time_str}{dur_str}")
    else:
        parts.append("No training today.")

    # Caffeine today (especially afternoon/evening) — "afternoon" is a
    # user-local concept, so the hour check uses local time.
    caffeine_events = _find_module_events("caffeine", recent_events)
    todays_caffeine = _filter_events_for_date(
        caffeine_events, shared_ctx.time_session.date, shared_ctx,
    )
    if todays_caffeine:
        parts.append(f"Caffeine today ({len(todays_caffeine)}):")
        for c in todays_caffeine[:5]:
            c_time = c.get("event_date")
            if isinstance(c_time, datetime):
                local_c = c_time if c_time.tzinfo else c_time.replace(
                    tzinfo=timezone.utc,
                )
                local_c = local_c.astimezone(tz)
                c_time_str = (
                    local_c.strftime("%I:%M%p").lower().lstrip("0")
                )
                c_hour = local_c.hour
            else:
                c_time_str = "unknown"
                c_hour = 0
            source = c.get("source") or "caffeine"
            flag = " [AFTERNOON/EVENING]" if 12 <= c_hour < 22 else ""
            parts.append(f"  - {source} at {c_time_str}{flag}")
    else:
        parts.append("No caffeine today.")

    # Last night's sleep
    sleep_events = _find_module_events("sleep", recent_events)
    if sleep_events:
        last_sleep = sleep_events[0]
        hours = last_sleep.get("total_hours")
        quality = last_sleep.get("quality") or last_sleep.get("sleep_quality")
        sleep_str = "Last sleep:"
        if hours:
            sleep_str += f" {hours}h"
        if quality:
            sleep_str += f", quality: {quality}"
        parts.append(sleep_str)
    else:
        parts.append("No recent sleep data.")

    return "\n".join(parts)


# ------------------------------------------------------------------
# Mental-state-specific evaluator
# ------------------------------------------------------------------


def _evaluate_mental_state(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Mental state module: training/fitness-focused motivation check.

    Only triggers when there's a concrete reason: negative follow-up,
    training drop/stoppage, persistent poor sleep, or competition context.
    """
    today_str = shared_ctx.time_session.date

    # --- Hard rule: max 1 per day ---
    todays_mental = _filter_events_for_date(
        _find_module_events("mental_state", recent_events),
        today_str,
        shared_ctx,
    )
    if todays_mental:
        logger.debug("Mental state: already have a reading today, skipping")
        return None

    # --- Hard rule: already asked and answered today ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "mental_state" in asked_modules_today:
        logger.debug("Mental state: already asked and answered today, skipping")
        return None

    # --- Gather context for trigger evaluation ---
    all_mental = _find_module_events("mental_state", recent_events)
    all_training = _find_module_events("training", recent_events)
    all_sleep = _find_module_events("sleep", recent_events)
    all_competition = _find_module_events("competition", recent_events)

    # --- Trigger 1: Last mental state was negative, needs follow-up ---
    trigger_negative_followup = False
    last_mood_desc = None
    if all_mental:
        last_mental = all_mental[0]
        last_mood_desc = last_mental.get("mood_description")
        if last_mood_desc in _NEGATIVE_MOODS:
            trigger_negative_followup = True

    # --- Trigger 2: Training performance drop or stoppage ---
    trigger_training_drop = False
    training_drop_detail = ""
    training_mem = _find_module_memory("training", module_memories)

    # Check for missed training days: look at recent days where user
    # has training templates but no training events
    if training_mem:
        templates = getattr(training_mem, "templates", None)
        has_training_schedule = templates is not None and (
            isinstance(templates, dict) and len(templates) > 0
            or hasattr(templates, "__dict__") and any(
                v for k, v in vars(templates).items() if not k.startswith("_")
            )
        )

        if has_training_schedule:
            # Count recent days without training (from recent_events, last 3-5 days).
            # Must match ``today_str`` (user-local) — compare on the user's
            # calendar day, not UTC.
            recent_training_dates = set()
            for t_evt in all_training:
                t_date = t_evt.get("event_date")
                if isinstance(t_date, datetime):
                    recent_training_dates.add(_to_local_ymd(t_date, shared_ctx))

            # If no training in last N days despite having a schedule
            if today_str not in recent_training_dates:
                # Count consecutive days without training going backward
                from datetime import timedelta
                try:
                    from datetime import date as date_type
                    parts = today_str.split("-")
                    today_date = date_type(int(parts[0]), int(parts[1]), int(parts[2]))
                    missed_days = 0
                    for i in range(1, 6):  # Check last 5 days
                        check_date = (today_date - timedelta(days=i)).strftime("%Y-%m-%d")
                        if check_date not in recent_training_dates:
                            missed_days += 1
                        else:
                            break
                    if missed_days >= _MENTAL_STATE_MISSED_TRAINING_DAYS:
                        trigger_training_drop = True
                        training_drop_detail = (
                            f"User has training schedule but missed {missed_days} "
                            f"consecutive days of training."
                        )
                except Exception:
                    pass

    # --- Trigger 3: Persistent poor sleep (2+ days) ---
    trigger_poor_sleep = False
    poor_sleep_detail = ""
    if all_sleep:
        poor_sleep_count = 0
        for s_evt in all_sleep[:5]:  # Check last 5 sleep events
            quality = s_evt.get("quality") or s_evt.get("sleep_quality")
            total_hours = s_evt.get("total_hours")
            is_poor = False
            if quality and str(quality).lower() in ("poor", "terrible", "very_poor", "bad"):
                is_poor = True
            elif total_hours is not None and total_hours < 5:
                is_poor = True
            if is_poor:
                poor_sleep_count += 1
            else:
                break  # Consecutive streak broken
        if poor_sleep_count >= _MENTAL_STATE_POOR_SLEEP_STREAK:
            trigger_poor_sleep = True
            poor_sleep_detail = f"{poor_sleep_count} consecutive nights of poor sleep."

    # --- Trigger 4: Competition context ---
    trigger_competition = False
    competition_detail = ""
    if all_competition:
        # Check for very recent competition (last 2 days)
        for c_evt in all_competition[:3]:
            c_date = c_evt.get("event_date")
            if isinstance(c_date, datetime):
                c_date_str = _to_local_ymd(c_date, shared_ctx)
                # Recent competition (today or yesterday)
                if c_date_str == today_str:
                    trigger_competition = True
                    c_name = c_evt.get("event_name") or c_evt.get("sport") or "competition"
                    competition_detail = f"Competition today: {c_name}."
                    break
                try:
                    from datetime import date as date_type, timedelta
                    parts = today_str.split("-")
                    today_date = date_type(int(parts[0]), int(parts[1]), int(parts[2]))
                    c_parts = c_date_str.split("-")
                    c_date_obj = date_type(int(c_parts[0]), int(c_parts[1]), int(c_parts[2]))
                    days_diff = (today_date - c_date_obj).days
                    if 0 < days_diff <= 2:
                        trigger_competition = True
                        c_name = c_evt.get("event_name") or c_evt.get("sport") or "competition"
                        competition_detail = (
                            f"Recent competition ({days_diff} day(s) ago): {c_name}."
                        )
                        break
                except Exception:
                    pass

    # --- No trigger met? Skip entirely ---
    has_trigger = (
        trigger_negative_followup
        or trigger_training_drop
        or trigger_poor_sleep
        or trigger_competition
    )
    if not has_trigger:
        logger.debug("Mental state: no trigger conditions met, skipping")
        return None

    # --- Hard rule: last reading was positive and recent (< 3 days) ---
    # Even with a trigger, if the user just said they're fine, don't re-ask
    if all_mental and not trigger_negative_followup:
        last_mental = all_mental[0]
        last_mood_desc = last_mental.get("mood_description")
        if last_mood_desc and last_mood_desc not in _NEGATIVE_MOODS:
            last_date = last_mental.get("event_date")
            if last_date and hasattr(last_date, "strftime"):
                try:
                    from datetime import date as date_type, timedelta
                    parts = today_str.split("-")
                    today_date = date_type(int(parts[0]), int(parts[1]), int(parts[2]))
                    last_date_obj = last_date.date() if hasattr(last_date, "date") else None
                    if last_date_obj:
                        days_since = (today_date - last_date_obj).days
                        if days_since < _MENTAL_STATE_POSITIVE_RECENCY_DAYS:
                            logger.debug(
                                "Mental state: last reading positive %d days ago, skipping",
                                days_since,
                            )
                            return None
                except Exception:
                    pass

    # --- Build context for LLM ---
    module_data = _build_mental_state_module_data(
        module_memories, all_mental, all_training, all_sleep,
        all_competition, shared_ctx,
        trigger_negative_followup, trigger_training_drop,
        trigger_poor_sleep, trigger_competition,
        training_drop_detail, poor_sleep_detail, competition_detail,
    )

    # --- Determine force priority based on trigger ---
    force_priority = None
    if trigger_negative_followup or trigger_competition:
        force_priority = PriorityTier.HIGH
    elif trigger_training_drop:
        force_priority = PriorityTier.MEDIUM

    # --- Build hint ---
    hints = []
    if trigger_negative_followup:
        hints.append(f"Follow-up: last mood was '{last_mood_desc}'")
    if trigger_training_drop:
        hints.append(training_drop_detail)
    if trigger_poor_sleep:
        hints.append(poor_sleep_detail)
    if trigger_competition:
        hints.append(competition_detail)
    force_hint = "; ".join(hints) if hints else None

    return _call_llm_for_module(
        "mental_state", module_data, shared_ctx, shared_text,
        force_priority=force_priority,
        force_hint=force_hint,
    )


def _build_mental_state_module_data(
    module_memories: dict[Any, Any],
    all_mental: list[dict[str, Any]],
    all_training: list[dict[str, Any]],
    all_sleep: list[dict[str, Any]],
    all_competition: list[dict[str, Any]],
    shared_ctx: Any,
    trigger_negative_followup: bool,
    trigger_training_drop: bool,
    trigger_poor_sleep: bool,
    trigger_competition: bool,
    training_drop_detail: str,
    poor_sleep_detail: str,
    competition_detail: str,
) -> str:
    """Build focused context for the mental state LLM call."""
    parts: list[str] = []

    # Mental state memory
    mem = _find_module_memory("mental_state", module_memories)
    if mem:
        notes = getattr(mem, "memory_notes", "")
        if notes:
            parts.append(f"Memory notes: {notes}")
        baselines = getattr(mem, "baselines", None)
        if baselines:
            baseline_str = _format_baselines(baselines)
            if baseline_str:
                parts.append(f"Baselines: {baseline_str}")
    else:
        parts.append("No mental state memory available (may be a new user).")

    # Active triggers
    parts.append("\n--- ACTIVE TRIGGERS (why this check was initiated) ---")
    if trigger_negative_followup and all_mental:
        last = all_mental[0]
        date_str = _to_local_ymd(last.get("event_date"), shared_ctx)
        parts.append(
            f"NEGATIVE FOLLOW-UP: Last mood was '{last.get('mood_description')}' "
            f"(mood: {last.get('mood')}/10, stress: {last.get('stress_level')}/10) "
            f"on {date_str}."
        )
        factors = last.get("contributing_factors", [])
        if factors:
            parts.append(f"  Contributing factors: {', '.join(str(f) for f in factors)}")
        coping = last.get("coping_actions", [])
        if coping:
            parts.append(f"  Coping actions taken: {', '.join(str(a) for a in coping)}")
    if trigger_training_drop:
        parts.append(f"TRAINING DROP: {training_drop_detail}")
    if trigger_poor_sleep:
        parts.append(f"POOR SLEEP STREAK: {poor_sleep_detail}")
    if trigger_competition:
        parts.append(f"COMPETITION CONTEXT: {competition_detail}")

    # Recent mental state history (last 3-5 readings for trend)
    if all_mental:
        parts.append(f"\n--- Recent mental state readings ({min(len(all_mental), 5)}) ---")
        for i, evt in enumerate(all_mental[:5]):
            date_str = _to_local_ymd(evt.get("event_date"), shared_ctx)
            mood = evt.get("mood", "?")
            mood_desc = evt.get("mood_description", "")
            stress = evt.get("stress_level", "?")
            motivation = evt.get("motivation_level", "?")
            parts.append(
                f"  {i + 1}. {date_str}: mood={mood}/10 ({mood_desc}), "
                f"stress={stress}/10, motivation={motivation}/10"
            )
    else:
        parts.append("\nNo previous mental state readings (new user or first check).")

    # Training context (recent sessions, only what's relevant)
    if all_training:
        parts.append(f"\n--- Recent training ({min(len(all_training), 5)} sessions) ---")
        for i, t in enumerate(all_training[:5]):
            date_str = _to_local_ymd(t.get("event_date"), shared_ctx)
            t_type = t.get("training_type") or t.get("name") or "training"
            rpe = t.get("rpe")
            rpe_str = f", RPE={rpe}/10" if rpe else ""
            parts.append(f"  {i + 1}. {date_str}: {t_type}{rpe_str}")
    else:
        parts.append("\nNo recent training data.")

    # Sleep context (only if poor sleep trigger is active)
    if trigger_poor_sleep and all_sleep:
        parts.append(f"\n--- Recent sleep ({min(len(all_sleep), 5)} nights) ---")
        for i, s in enumerate(all_sleep[:5]):
            date_str = _to_local_ymd(s.get("event_date"), shared_ctx)
            hours = s.get("total_hours", "?")
            quality = s.get("quality") or s.get("sleep_quality") or "?"
            parts.append(f"  {i + 1}. {date_str}: {hours}h, quality={quality}")

    # Competition context (only if competition trigger is active)
    if trigger_competition and all_competition:
        parts.append("\n--- Recent competition ---")
        c = all_competition[0]
        date_str = _to_local_ymd(c.get("event_date"), shared_ctx)
        c_name = c.get("event_name") or c.get("sport") or "competition"
        c_type = c.get("competition_type", "")
        perf = c.get("performance_quality", "")
        prep = c.get("preparation_rating", "")
        parts.append(f"  {c_name} ({c_type}) on {date_str}")
        if perf:
            parts.append(f"  Performance: {perf}")
        if prep:
            parts.append(f"  Preparation: {prep}")
        feel = c.get("feel")
        if feel and isinstance(feel, dict):
            parts.append(
                f"  Feel: energy={feel.get('energy', '?')}/10, "
                f"focus={feel.get('focus', '?')}/10, "
                f"confidence={feel.get('confidence', '?')}/10"
            )

    return "\n".join(parts)


# ------------------------------------------------------------------
# Recovery-specific evaluator
# ------------------------------------------------------------------


def _evaluate_recovery(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[list[QuestionIntent]]:
    """Recovery module: generates up to 2 intents (check-in + action).

    Uses training-aware triggers to decide when recovery data collection
    matters. Returns a list because recovery can produce two intents.
    """
    from datetime import date as date_type, timedelta

    today_str = shared_ctx.time_session.date

    # --- Fetch recovery events (two collections) ---
    todays_checkins = _filter_events_for_date(
        recent_events.get("RecoveryCheckin", []), today_str, shared_ctx,
    )
    todays_actions = _filter_events_for_date(
        recent_events.get("RecoveryAction", []), today_str, shared_ctx,
    )
    all_checkins = recent_events.get("RecoveryCheckin", [])
    all_actions = recent_events.get("RecoveryAction", [])

    # --- Already asked and answered today? ---
    asked_modules_today = {}
    for q in shared_ctx.call_context.questions_asked_today:
        if q.related_module and q.user_answered:
            # Track by data_needed to distinguish checkin vs action
            key = q.related_module
            asked_modules_today.setdefault(key, set())
            data = getattr(q, "data_needed", "") if hasattr(q, "data_needed") else ""
            asked_modules_today[key].add(data)

    has_checkin_today = len(todays_checkins) > 0
    has_action_today = len(todays_actions) > 0
    checkin_asked_today = "recovery" in {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }

    # --- Check minimum gap for checkin ---
    if todays_checkins:
        last_checkin = todays_checkins[0]
        last_time = last_checkin.get("event_date")
        if last_time and hasattr(last_time, "hour"):
            minutes_since = shared_ctx.time_session.minutes_since_midnight - (
                last_time.hour * 60 + last_time.minute
            )
            if minutes_since < _RECOVERY_MIN_GAP_HOURS * 60:
                has_checkin_today = True  # Treat as "already have one, too recent"

    # --- If both checkin AND action exist today, nothing to do ---
    if has_checkin_today and has_action_today and checkin_asked_today:
        logger.debug("Recovery: both checkin and action exist today, skipping")
        return None

    # --- Gather training context ---
    all_training = _find_module_events("training", recent_events)

    # Parse today's date
    try:
        parts = today_str.split("-")
        today_date = date_type(int(parts[0]), int(parts[1]), int(parts[2]))
    except Exception:
        logger.warning("Recovery: failed to parse today's date")
        return None

    # Find most recent training and days since. Convert the event's
    # UTC ``event_date`` to the user's local date so ``days_since`` is
    # counted in calendar days the user recognizes.
    last_training_date = None
    last_training_evt = None
    days_since_training = None
    for t_evt in all_training:
        t_date = t_evt.get("event_date")
        if isinstance(t_date, datetime):
            last_training_date_str = _to_local_ymd(t_date, shared_ctx)
            try:
                last_training_date = date_type.fromisoformat(
                    last_training_date_str,
                )
            except ValueError:
                last_training_date = None
            last_training_evt = t_evt
            if last_training_date:
                days_since_training = (today_date - last_training_date).days
            break

    # Find training from today
    todays_training = _filter_events_for_date(
        all_training, today_str, shared_ctx,
    )

    # --- Evaluate triggers ---
    triggers: list[dict[str, Any]] = []

    # Trigger 1: Morning after training (yesterday)
    if days_since_training == 1:
        t_type = last_training_evt.get("training_type") or last_training_evt.get("name") or "training"
        rpe = last_training_evt.get("rpe")
        priority = PriorityTier.HIGH if rpe and rpe >= 8 else PriorityTier.MEDIUM
        triggers.append({
            "name": "morning_after_training",
            "detail": f"Trained yesterday: {t_type}" + (f" (RPE {rpe}/10)" if rpe else ""),
            "priority": priority,
        })

    # Trigger 2: Same evening after heavy training today
    if todays_training:
        latest_today = todays_training[0]
        rpe = latest_today.get("rpe")
        t_type = latest_today.get("training_type") or latest_today.get("name") or "training"
        if shared_ctx.time_session.hour >= 17:  # Evening
            triggers.append({
                "name": "evening_after_training",
                "detail": f"Trained today: {t_type}" + (f" (RPE {rpe}/10)" if rpe else ""),
                "priority": PriorityTier.MEDIUM,
            })

    # Trigger 3: DOMS peak window (2-3 days after heavy training)
    if days_since_training is not None and days_since_training in _RECOVERY_DOMS_PEAK_DAYS:
        rpe = last_training_evt.get("rpe") if last_training_evt else None
        if rpe and rpe >= 7:  # Only for moderate-to-heavy sessions
            t_type = last_training_evt.get("training_type") or "training"
            triggers.append({
                "name": "doms_peak_window",
                "detail": (
                    f"Heavy session ({t_type}, RPE {rpe}) was {days_since_training} "
                    f"days ago — DOMS may be peaking now."
                ),
                "priority": PriorityTier.HIGH,
            })

    # Trigger 4: Rest day after training (trained 2+ days ago, not yesterday, not today)
    if (
        days_since_training is not None
        and 2 <= days_since_training <= _RECOVERY_MAX_DAYS_SINCE_TRAINING
        and not todays_training
        and days_since_training not in _RECOVERY_DOMS_PEAK_DAYS  # Avoid overlap with trigger 3
    ):
        triggers.append({
            "name": "rest_day_check",
            "detail": f"Last training was {days_since_training} days ago. Rest day recovery check.",
            "priority": PriorityTier.MEDIUM,
        })

    # Trigger 5: Previous checkin showed concerning signals
    if all_checkins:
        last_checkin = all_checkins[0]
        soreness = last_checkin.get("overall_soreness")
        readiness = last_checkin.get("readiness_to_train")
        soreness_areas = last_checkin.get("soreness_areas", [])

        # Sharp pain flag
        has_sharp_pain = any(
            (a.get("type") == "sharp_pain" if isinstance(a, dict) else False)
            for a in soreness_areas
        )
        if has_sharp_pain:
            sharp_parts = [
                a.get("body_part", "unknown")
                for a in soreness_areas
                if isinstance(a, dict) and a.get("type") == "sharp_pain"
            ]
            triggers.append({
                "name": "sharp_pain_followup",
                "detail": f"Sharp pain reported in: {', '.join(str(p) for p in sharp_parts)}.",
                "priority": PriorityTier.CRITICAL,
            })

        # High soreness follow-up
        elif soreness and soreness >= _RECOVERY_HIGH_SORENESS:
            triggers.append({
                "name": "high_soreness_followup",
                "detail": f"Last soreness was {soreness}/10.",
                "priority": PriorityTier.HIGH,
            })

        # Low readiness follow-up
        if readiness and readiness <= _RECOVERY_LOW_READINESS:
            triggers.append({
                "name": "low_readiness_followup",
                "detail": f"Last readiness-to-train was {readiness}/10.",
                "priority": PriorityTier.HIGH,
            })

        # Stagnant/worsening recovery
        if len(all_checkins) >= 2:
            prev_soreness = all_checkins[1].get("overall_soreness")
            curr_soreness = all_checkins[0].get("overall_soreness")
            if (
                prev_soreness and curr_soreness
                and curr_soreness >= prev_soreness
                and curr_soreness >= 5
            ):
                triggers.append({
                    "name": "stagnant_recovery",
                    "detail": (
                        f"Recovery not improving: soreness went from "
                        f"{prev_soreness}/10 to {curr_soreness}/10."
                    ),
                    "priority": PriorityTier.HIGH,
                })

    # Trigger 6: Back-to-back intense training
    if todays_training and days_since_training == 1:
        today_rpe = todays_training[0].get("rpe")
        yesterday_rpe = last_training_evt.get("rpe") if last_training_evt else None
        if today_rpe and yesterday_rpe and today_rpe >= 7 and yesterday_rpe >= 7:
            triggers.append({
                "name": "back_to_back_intense",
                "detail": (
                    f"Back-to-back intense sessions: yesterday RPE {yesterday_rpe}, "
                    f"today RPE {today_rpe}."
                ),
                "priority": PriorityTier.HIGH,
            })

    # Trigger 7: Poor sleep + recent training
    all_sleep = _find_module_events("sleep", recent_events)
    if all_sleep and days_since_training is not None and days_since_training <= 2:
        last_sleep = all_sleep[0]
        quality = last_sleep.get("quality") or last_sleep.get("sleep_quality")
        total_hours = last_sleep.get("total_hours")
        is_poor = False
        if quality and str(quality).lower() in ("poor", "terrible", "very_poor", "bad"):
            is_poor = True
        elif total_hours is not None and total_hours < 5:
            is_poor = True
        if is_poor:
            triggers.append({
                "name": "poor_sleep_recovery",
                "detail": (
                    f"Poor sleep ({total_hours}h, quality={quality}) + "
                    f"trained {days_since_training} day(s) ago."
                ),
                "priority": PriorityTier.HIGH,
            })

    # Trigger 8: New user / no routine — still ask about actions
    recovery_mem = _find_module_memory("recovery", module_memories)
    has_routine = False
    if recovery_mem:
        templates = getattr(recovery_mem, "templates", None)
        if templates:
            pw = getattr(templates, "post_workout_recovery", None)
            rd = getattr(templates, "rest_day_routine", None)
            has_routine = bool(
                (pw and getattr(pw, "actions", None))
                or (rd and getattr(rd, "actions", None))
            )

    if not has_routine and days_since_training is not None and days_since_training <= 2:
        triggers.append({
            "name": "new_user_action_discovery",
            "detail": "No established recovery routine. Discover what they do for recovery.",
            "priority": PriorityTier.LOW,
        })

    # --- No triggers? ---
    if not triggers:
        # Last check: if no training in 5+ days AND last checkin was positive, skip
        if days_since_training is None or days_since_training > _RECOVERY_MAX_DAYS_SINCE_TRAINING:
            logger.debug("Recovery: no recent training and no triggers, skipping")
            return None
        logger.debug("Recovery: no triggers met, skipping")
        return None

    # --- Build context and call LLM ---
    highest_priority = min(
        (t["priority"] for t in triggers), key=lambda p: p.value
    )
    trigger_details = [t["detail"] for t in triggers]
    trigger_names = [t["name"] for t in triggers]

    module_data = _build_recovery_module_data(
        module_memories, recent_events, all_checkins, all_actions,
        all_training, shared_ctx, triggers, today_date,
    )

    # Determine which intents we could potentially generate.
    need_checkin = not has_checkin_today and not checkin_asked_today
    need_action = not has_action_today

    if not need_checkin and not need_action:
        return None

    # Single LLM call that returns separate check-in + action decisions.
    # This replaces the old two-call approach where both calls saw the
    # same prompt and the action call relied on a ``force_hint`` prefix
    # ("Recovery action: ...") as the only differentiator.
    decision = _call_recovery_dual_decision(
        module_data, shared_ctx, shared_text,
    )
    if decision is None:
        return None

    framing_map = {
        "confirmation": IntentFraming.CONFIRMATION,
        "open_ended": IntentFraming.OPEN_ENDED,
        "status_check": IntentFraming.STATUS_CHECK,
        "follow_up": IntentFraming.FOLLOW_UP,
    }

    intents: list[QuestionIntent] = []

    if need_checkin and decision.should_ask_checkin:
        intents.append(QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="recovery",
            data_needed="recovery_checkin",
            reason=decision.checkin_reason,
            priority_tier=highest_priority,
            framing=framing_map.get(
                decision.checkin_framing, IntentFraming.OPEN_ENDED,
            ),
            memory_hint=decision.checkin_hint or "; ".join(trigger_details),
        ))

    if need_action and decision.should_ask_action:
        intents.append(QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="recovery",
            data_needed="recovery_action",
            reason=decision.action_reason,
            priority_tier=PriorityTier(
                min(highest_priority.value + 1, 4),
            ),
            framing=framing_map.get(
                decision.action_framing, IntentFraming.OPEN_ENDED,
            ),
            memory_hint=decision.action_hint or "; ".join(trigger_details),
        ))

    return intents if intents else None


def _call_recovery_dual_decision(
    module_data: str,
    shared_ctx: Any,
    shared_text: str,
) -> Optional[RecoveryDualDecision]:
    """Single LLM call that returns explicit check-in + action decisions.

    Uses the same recovery system/user prompt pair from
    ``situational_prompts`` — the prompt already describes both check-in
    and action intents in detail. The only change is the response model:
    ``RecoveryDualDecision`` instead of ``SituationalModuleDecision``.
    """
    from calorify.core.llm import get_llm_provider
    from calorify.voice.question_engine.situational_prompts import MODULE_PROMPTS

    system_prompt, user_prompt_template = MODULE_PROMPTS.get("recovery", (None, None))
    if not system_prompt or not user_prompt_template:
        logger.warning("No prompts found for recovery module")
        return None

    standard_rules = _build_standard_rules("recovery", shared_ctx)

    user_prompt = user_prompt_template.format(
        shared_context=shared_text,
        module_data=module_data,
        standard_rules=standard_rules,
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        llm = get_llm_provider("openai")
        result = llm.complete_structured(
            messages=messages,
            response_model=RecoveryDualDecision,
            model="gpt-5.4-mini-2026-03-17",
        )

        if isinstance(result, dict):
            return RecoveryDualDecision(**result)
        return result
    except Exception:
        logger.error("Recovery dual-decision LLM call failed", exc_info=True)
        return None


def _build_recovery_module_data(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    all_checkins: list[dict[str, Any]],
    all_actions: list[dict[str, Any]],
    all_training: list[dict[str, Any]],
    shared_ctx: Any,
    triggers: list[dict[str, Any]],
    today_date: Any,
) -> str:
    """Build comprehensive context for the recovery LLM call."""
    parts: list[str] = []

    # Recovery memory
    mem = _find_module_memory("recovery", module_memories)
    if mem:
        notes = getattr(mem, "memory_notes", "")
        if notes:
            parts.append(f"Memory notes: {notes}")
        baselines = getattr(mem, "baselines", None)
        if baselines:
            baseline_str = _format_baselines(baselines)
            if baseline_str:
                parts.append(f"Baselines: {baseline_str}")
            # Include recovery_by_intensity if available
            rbi = getattr(baselines, "recovery_by_intensity", None)
            if rbi and isinstance(rbi, dict):
                parts.append("Recovery by intensity:")
                for intensity, profile in rbi.items():
                    if isinstance(profile, dict):
                        hrs = profile.get("typical_hours_to_ready", "?")
                        peak = profile.get("typical_peak_soreness", "?")
                        peak_day = profile.get("typical_doms_peak_day", "?")
                        samples = profile.get("sample_count", 0)
                    else:
                        hrs = getattr(profile, "typical_hours_to_ready", "?")
                        peak = getattr(profile, "typical_peak_soreness", "?")
                        peak_day = getattr(profile, "typical_doms_peak_day", "?")
                        samples = getattr(profile, "sample_count", 0)
                    parts.append(
                        f"  {intensity}: {hrs}h to ready, peak soreness {peak}/10 "
                        f"on day {peak_day}, based on {samples} sessions"
                    )
            # Frequent soreness areas
            fsa = getattr(baselines, "frequent_soreness_areas", [])
            if fsa:
                parts.append(f"Frequent soreness areas: {', '.join(fsa)}")
        # Templates
        templates = getattr(mem, "templates", None)
        if templates:
            pw = getattr(templates, "post_workout_recovery", None)
            if pw and getattr(pw, "actions", None):
                action_strs = []
                for a in pw.actions:
                    if isinstance(a, dict):
                        a_type = a.get("action_type", "unknown")
                        dur = a.get("typical_duration_minutes")
                        areas = a.get("typical_body_areas", [])
                    else:
                        a_type = getattr(a, "action_type", "unknown")
                        dur = getattr(a, "typical_duration_minutes", None)
                        areas = getattr(a, "typical_body_areas", [])
                    s = a_type
                    if dur:
                        s += f" ({dur}min)"
                    if areas:
                        s += f" [{', '.join(areas)}]"
                    action_strs.append(s)
                freq = getattr(pw, "frequency_14d", None)
                status = getattr(pw, "status", None)
                parts.append(
                    f"Post-workout routine: {', '.join(action_strs)}"
                    + (f" (freq: {freq}/14d, {status})" if freq else "")
                )
            rd = getattr(templates, "rest_day_routine", None)
            if rd and getattr(rd, "actions", None):
                action_strs = []
                for a in rd.actions:
                    if isinstance(a, dict):
                        a_type = a.get("action_type", "unknown")
                    else:
                        a_type = getattr(a, "action_type", "unknown")
                    action_strs.append(a_type)
                parts.append(f"Rest day routine: {', '.join(action_strs)}")
    else:
        parts.append("No recovery memory available (may be a new user).")

    # Active triggers
    parts.append("\n--- ACTIVE TRIGGERS ---")
    for t in triggers:
        parts.append(f"  {t['name'].upper()}: {t['detail']}")

    # Recent recovery check-ins
    if all_checkins:
        parts.append(f"\n--- Recent recovery check-ins ({min(len(all_checkins), 5)}) ---")
        for i, evt in enumerate(all_checkins[:5]):
            date_str = _to_local_ymd_hm(evt.get("event_date"), shared_ctx)
            soreness = evt.get("overall_soreness", "?")
            fatigue = evt.get("overall_fatigue", "?")
            readiness = evt.get("readiness_to_train", "?")
            areas = evt.get("soreness_areas", [])
            area_strs = []
            for a in areas:
                if isinstance(a, dict):
                    bp = a.get("body_part", "?")
                    sev = a.get("severity", "?")
                    stype = a.get("type", "")
                    s = f"{bp}={sev}/10"
                    if stype:
                        s += f" ({stype})"
                    area_strs.append(s)
            areas_text = f" | Areas: {', '.join(area_strs)}" if area_strs else ""
            parts.append(
                f"  {i + 1}. {date_str}: soreness={soreness}/10, "
                f"fatigue={fatigue}/10, readiness={readiness}/10{areas_text}"
            )
    else:
        parts.append("\nNo previous recovery check-ins.")

    # Recent recovery actions
    if all_actions:
        parts.append(f"\n--- Recent recovery actions ({min(len(all_actions), 5)}) ---")
        for i, evt in enumerate(all_actions[:5]):
            date_str = _to_local_ymd_hm(evt.get("event_date"), shared_ctx)
            action = evt.get("action_type", "unknown")
            dur = evt.get("duration_minutes")
            areas = evt.get("body_areas", [])
            benefit = evt.get("perceived_benefit")
            s = f"  {i + 1}. {date_str}: {action}"
            if dur:
                s += f" ({dur}min)"
            if areas:
                s += f" [{', '.join(areas)}]"
            if benefit:
                s += f" benefit={benefit}/10"
            parts.append(s)
    else:
        parts.append("\nNo recent recovery actions logged.")

    # Recent training (what needs recovering FROM)
    if all_training:
        parts.append(f"\n--- Recent training ({min(len(all_training), 7)}) ---")
        for i, t in enumerate(all_training[:7]):
            date_str = _to_local_ymd_hm(t.get("event_date"), shared_ctx)
            t_type = t.get("training_type") or t.get("name") or "training"
            rpe = t.get("rpe")
            duration = t.get("duration_minutes")
            muscle_groups = t.get("muscle_groups") or t.get("body_parts") or []
            s = f"  {i + 1}. {date_str}: {t_type}"
            if rpe:
                s += f" (RPE {rpe}/10)"
            if duration:
                s += f" {duration}min"
            if muscle_groups:
                if isinstance(muscle_groups, list):
                    s += f" [{', '.join(str(m) for m in muscle_groups)}]"
                else:
                    s += f" [{muscle_groups}]"
            parts.append(s)
    else:
        parts.append("\nNo recent training data.")

    # Cross-module: sleep
    all_sleep = _find_module_events("sleep", recent_events)
    if all_sleep:
        parts.append("\n--- Recent sleep (last 3 nights) ---")
        for i, s_evt in enumerate(all_sleep[:3]):
            date_str = _to_local_ymd(s_evt.get("event_date"), shared_ctx)
            hours = s_evt.get("total_hours", "?")
            quality = s_evt.get("quality") or s_evt.get("sleep_quality") or "?"
            parts.append(f"  {i + 1}. {date_str}: {hours}h, quality={quality}")

    # Cross-module: mental state (stress signal)
    all_mental = _find_module_events("mental_state", recent_events)
    if all_mental:
        last_mental = all_mental[0]
        mood_desc = last_mental.get("mood_description", "")
        stress = last_mental.get("stress_level")
        if mood_desc or stress:
            mental_str = "Recent mental state:"
            if mood_desc:
                mental_str += f" mood={mood_desc}"
            if stress:
                mental_str += f", stress={stress}/10"
            parts.append(f"\n{mental_str}")

    # Cross-module: energy
    all_energy = _find_module_events("energy", recent_events)
    if all_energy:
        last_energy = all_energy[0]
        level = last_energy.get("energy_level")
        trend = last_energy.get("trend")
        if level:
            energy_str = f"Recent energy: {level}/10"
            if trend:
                energy_str += f" ({trend})"
            parts.append(energy_str)

    return "\n".join(parts)


# ------------------------------------------------------------------
# Illness-specific evaluator (pure code, no LLM)
# ------------------------------------------------------------------


def _evaluate_illness(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Illness module: pure code-driven, no LLM needed.

    State machine logic:
    - onset/active/worsening → Tier 1 (Critical), ask every conversation
    - recovering → Tier 2 (High), ask every conversation
    - resolved < 3 days ago → Tier 3 (Medium), one final check
    - resolved 3+ days or no illness → skip
    """
    today_str = shared_ctx.time_session.date

    # --- Already asked and answered today? ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "illness" in asked_modules_today:
        return None

    # --- Scan illness events directly (don't rely on health_status) ---
    illness_events = recent_events.get("IllnessEvent", [])
    if not illness_events:
        return None

    # Find the most recent illness event
    latest = illness_events[0]  # Events are pre-sorted newest-first
    status = (latest.get("status") or "").lower()

    if not status:
        return None

    # --- Build rich memory hint ---
    severity = latest.get("severity")
    illness_type = latest.get("illness_type", "unknown")
    symptoms = latest.get("symptoms", [])
    training_impact = latest.get("training_impact")
    appetite_impact = latest.get("appetite_impact")

    # Format event date in the user's local timezone so the comparison
    # against ``today_str`` (also user-local) is correct. Using UTC here
    # shifted the "days since last illness" count for non-UTC users.
    evt_date_str = _to_local_ymd(latest.get("event_date"), shared_ctx)

    # Count days since last event
    try:
        from datetime import date as date_type

        today_date = date_type.fromisoformat(today_str)
        event_date = date_type.fromisoformat(evt_date_str)
        days_since = (today_date - event_date).days
    except (ValueError, TypeError):
        days_since = 0

    # Symptom summary for hint
    symptom_names = []
    if isinstance(symptoms, list):
        for s in symptoms[:5]:
            if isinstance(s, dict):
                name = s.get("symptom") or s.get("name", "")
                if name:
                    symptom_names.append(name)
            elif isinstance(s, str):
                symptom_names.append(s)
    symptom_str = ", ".join(symptom_names) if symptom_names else "not specified"

    # --- State machine decision ---
    if status in _ILLNESS_ACTIVE_STATUSES:
        severity_note = f", severity {severity}/10" if severity else ""
        hint_parts = [
            f"Active illness ({illness_type}, status={status}{severity_note})",
            f"symptoms: {symptom_str}",
            f"reported {days_since}d ago",
        ]
        if training_impact:
            hint_parts.append(f"training impact: {training_impact}")
        if appetite_impact:
            hint_parts.append(f"appetite impact: {appetite_impact}")

        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="illness",
            data_needed="illness_status_update",
            reason=f"Active illness ({illness_type}, {status}) — need status update",
            priority_tier=PriorityTier.CRITICAL,
            framing=IntentFraming.STATUS_CHECK,
            memory_hint="; ".join(hint_parts),
        )

    if status == _ILLNESS_RECOVERING_STATUS:
        hint_parts = [
            f"Recovering from {illness_type}",
            f"symptoms were: {symptom_str}",
            f"last update {days_since}d ago",
        ]
        if training_impact:
            hint_parts.append(f"training impact was: {training_impact}")

        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="illness",
            data_needed="illness_recovery_check",
            reason=f"Recovering from {illness_type} — check progress",
            priority_tier=PriorityTier.HIGH,
            framing=IntentFraming.FOLLOW_UP,
            memory_hint="; ".join(hint_parts),
        )

    if status == _ILLNESS_RESOLVED_STATUS:
        if days_since <= _ILLNESS_POST_RESOLVED_DAYS:
            return QuestionIntent(
                source=IntentSource.SITUATIONAL,
                module="illness",
                data_needed="illness_post_resolved_check",
                reason=f"{illness_type} resolved {days_since}d ago — final check",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.FOLLOW_UP,
                memory_hint=(
                    f"Recently resolved {illness_type} ({days_since}d ago); "
                    f"symptoms were: {symptom_str}; confirming full recovery"
                ),
            )
        # Resolved 3+ days ago — no need to ask
        return None

    # Unknown status — skip
    return None


# ------------------------------------------------------------------
# Injury-specific evaluator (pure code, no LLM)
# ------------------------------------------------------------------


def _evaluate_injury(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Injury module: pure code-driven, no LLM needed.

    State machine logic:
    - new/active → Tier 1 (Critical), ask every conversation
    - recovering → Tier 2 (High), ask every conversation
    - chronic → Tier 3 (Medium), periodic check (every 3+ days since last update)
    - resolved ≤ 5 days ago → Tier 3 (Medium), final confirmation
    - resolved > 5 days or no injury → skip
    """
    today_str = shared_ctx.time_session.date

    # --- Already asked and answered today? ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "injury" in asked_modules_today:
        return None

    # --- Scan injury events directly ---
    injury_events = recent_events.get("InjuryEvent", [])
    if not injury_events:
        return None

    # Find the most recent injury event
    latest = injury_events[0]  # Events are pre-sorted newest-first
    status = (latest.get("status") or "").lower()

    if not status:
        return None

    # --- Extract fields for memory hint ---
    body_part = latest.get("body_part", "unknown")
    side = latest.get("side")
    injury_type = latest.get("injury_type")
    pain_level = latest.get("pain_level")
    training_impact = latest.get("training_impact")
    affected_exercises = latest.get("affected_exercises", [])
    onset_type = latest.get("onset_type")
    onset_context = latest.get("onset_context")
    triggering_exercise = latest.get("triggering_exercise")
    treatment = latest.get("treatment", [])

    # Location string: "left knee", "right shoulder", etc.
    location = f"{side} {body_part}" if side and side != "center" else body_part

    evt_date_str = _to_local_ymd(latest.get("event_date"), shared_ctx)

    # Days since last update — both sides of the subtraction are in the
    # user's local timezone.
    try:
        from datetime import date as date_type

        today_date = date_type.fromisoformat(today_str)
        event_date = date_type.fromisoformat(evt_date_str)
        days_since = (today_date - event_date).days
    except (ValueError, TypeError):
        days_since = 0

    # --- Build common hint parts ---
    hint_parts = [f"{location}"]
    if injury_type:
        hint_parts[0] += f" ({injury_type})"
    if pain_level:
        hint_parts.append(f"pain {pain_level}/10")
    if onset_type:
        hint_parts.append(f"onset: {onset_type}")
    if onset_context:
        ctx_str = f"context: {onset_context}"
        if triggering_exercise:
            ctx_str += f" ({triggering_exercise})"
        hint_parts.append(ctx_str)
    if training_impact:
        hint_parts.append(f"training impact: {training_impact}")
    if affected_exercises:
        hint_parts.append(f"affected exercises: {', '.join(affected_exercises[:3])}")
    if treatment:
        treat_strs = [t.value if hasattr(t, "value") else str(t) for t in treatment[:3]]
        hint_parts.append(f"treatment: {', '.join(treat_strs)}")
    hint_parts.append(f"last update {days_since}d ago")

    # --- State machine decision ---
    if status in _INJURY_ACTIVE_STATUSES:
        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="injury",
            data_needed="injury_status_update",
            reason=f"Active injury ({location}, {status}) — need status update",
            priority_tier=PriorityTier.CRITICAL,
            framing=IntentFraming.STATUS_CHECK,
            memory_hint=f"Active injury: {'; '.join(hint_parts)}",
        )

    if status == "recovering":
        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="injury",
            data_needed="injury_recovery_check",
            reason=f"Recovering from {location} injury — check progress",
            priority_tier=PriorityTier.HIGH,
            framing=IntentFraming.FOLLOW_UP,
            memory_hint=f"Recovering: {'; '.join(hint_parts)}",
        )

    if status == "chronic":
        if days_since >= _INJURY_CHRONIC_RECHECK_DAYS:
            return QuestionIntent(
                source=IntentSource.SITUATIONAL,
                module="injury",
                data_needed="injury_chronic_check",
                reason=f"Chronic {location} injury — periodic check ({days_since}d since last update)",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.STATUS_CHECK,
                memory_hint=f"Chronic injury: {'; '.join(hint_parts)}",
            )
        return None

    if status == "resolved":
        if days_since <= _INJURY_POST_RESOLVED_DAYS:
            return QuestionIntent(
                source=IntentSource.SITUATIONAL,
                module="injury",
                data_needed="injury_post_resolved_check",
                reason=f"{location} injury resolved {days_since}d ago — final check",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.FOLLOW_UP,
                memory_hint=f"Recently resolved: {'; '.join(hint_parts)}; confirming no relapse",
            )
        return None

    # Unknown status — skip
    return None


# ------------------------------------------------------------------
# Hunger/Satiety-specific evaluator (pure code, no LLM)
# ------------------------------------------------------------------


def _evaluate_hunger_satiety(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Hunger/Satiety module: pure code-driven, no LLM needed.

    Three-phase logic:
    1. Baseline (< 2 events total) — ask proactively to establish patterns
    2. Reactive — follow up on cravings/high hunger, stop after 2 consecutive calm
    3. Re-check — no events for 7+ days, ask once to see if anything changed
    """
    today_str = shared_ctx.time_session.date

    # --- Already asked and answered today? ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "hunger_satiety" in asked_modules_today:
        return None

    # --- Fetch all hunger/satiety events ---
    all_events = recent_events.get("HungerSatietyEvent", [])

    # --- Phase 1: Baseline establishment ---
    if len(all_events) < _HUNGER_BASELINE_MIN_EVENTS:
        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="hunger_satiety",
            data_needed="hunger_baseline",
            reason="Establishing hunger/satiety baseline — fewer than "
            f"{_HUNGER_BASELINE_MIN_EVENTS} events recorded",
            priority_tier=PriorityTier.LOW,
            framing=IntentFraming.OPEN_ENDED,
            memory_hint="New user baseline: no hunger/satiety history yet; "
            "ask casually about appetite and cravings",
        )

    # --- Days since most recent event ---
    latest = all_events[0]
    evt_date_str = _to_local_ymd(latest.get("event_date"), shared_ctx)

    try:
        from datetime import date as date_type

        today_date = date_type.fromisoformat(today_str)
        event_date = date_type.fromisoformat(evt_date_str)
        days_since = (today_date - event_date).days
    except (ValueError, TypeError):
        days_since = 0

    # --- Phase 3: Periodic re-check (no events for 7+ days) ---
    if days_since >= _HUNGER_RECHECK_DAYS:
        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="hunger_satiety",
            data_needed="hunger_periodic_check",
            reason=f"No hunger/satiety data for {days_since} days — periodic check",
            priority_tier=PriorityTier.LOW,
            framing=IntentFraming.OPEN_ENDED,
            memory_hint=f"No hunger data for {days_since}d; check if appetite "
            "patterns have changed",
        )

    # --- Phase 2: Reactive follow-up cycle ---
    # Check if the last N events are all "calm" (no cravings, hunger < threshold)
    recent_calm_streak = 0
    for evt in all_events[:_HUNGER_CONSECUTIVE_CALM_TO_STOP]:
        hunger = evt.get("hunger_level", 5)
        craving = evt.get("craving")
        has_craving = bool(craving and craving.strip())
        if hunger < _HUNGER_HIGH_LEVEL and not has_craving:
            recent_calm_streak += 1
        else:
            break

    if recent_calm_streak >= _HUNGER_CONSECUTIVE_CALM_TO_STOP:
        # 2+ consecutive calm events — stop asking
        return None

    # There's a recent notable event — follow up
    last_hunger = latest.get("hunger_level", 5)
    last_craving = latest.get("craving")
    last_context = latest.get("context")
    last_time = latest.get("time_of_day")

    hint_parts = []
    if last_hunger >= _HUNGER_HIGH_LEVEL:
        hint_parts.append(f"high hunger ({last_hunger}/10)")
    if last_craving:
        hint_parts.append(f"craving: {last_craving}")
    if last_context:
        hint_parts.append(f"context: {last_context}")
    if last_time:
        hint_parts.append(f"time: {last_time}")
    hint_parts.append(f"{days_since}d ago")

    return QuestionIntent(
        source=IntentSource.SITUATIONAL,
        module="hunger_satiety",
        data_needed="hunger_follow_up",
        reason="Recent craving or elevated hunger — follow up",
        priority_tier=PriorityTier.LOW,
        framing=IntentFraming.FOLLOW_UP,
        memory_hint=f"Follow up: {'; '.join(hint_parts)}",
    )


# ------------------------------------------------------------------
# Body Composition-specific evaluator (pure code, no LLM)
# ------------------------------------------------------------------


def _evaluate_body_composition(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Body composition module: periodic weight check nudge.

    Simple interval-based logic — if no weight has been logged in the
    last N days, nudge the user once.
    """
    today_str = shared_ctx.time_session.date

    # --- Already asked and answered today? ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "body_composition" in asked_modules_today:
        return None

    # --- Fetch events ---
    all_events = recent_events.get("BodyCompositionEvent", [])

    # No events ever — ask once to see if they track weight
    if not all_events:
        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="body_composition",
            data_needed="weight_check",
            reason="No weight data recorded — initial check",
            priority_tier=PriorityTier.LOW,
            framing=IntentFraming.OPEN_ENDED,
            memory_hint="No weight history; ask if they track weight "
            "and when they last weighed themselves",
        )

    # --- Days since last weight event ---
    latest = all_events[0]
    evt_date_str = _to_local_ymd(latest.get("event_date"), shared_ctx)

    try:
        from datetime import date as date_type

        today_date = date_type.fromisoformat(today_str)
        event_date = date_type.fromisoformat(evt_date_str)
        days_since = (today_date - event_date).days
    except (ValueError, TypeError):
        days_since = 0

    if days_since >= _BODY_COMP_WEIGHT_CHECK_INTERVAL_DAYS:
        last_weight = latest.get("weight_kg") or latest.get("weight_lbs")
        weight_str = ""
        if last_weight:
            unit = "kg" if latest.get("weight_kg") else "lbs"
            weight_str = f"last recorded: {last_weight}{unit}; "

        return QuestionIntent(
            source=IntentSource.SITUATIONAL,
            module="body_composition",
            data_needed="weight_check",
            reason=f"No weight logged for {days_since} days — periodic nudge",
            priority_tier=PriorityTier.LOW,
            framing=IntentFraming.OPEN_ENDED,
            memory_hint=f"{weight_str}{days_since}d since last weigh-in; "
            "ask when they last measured",
        )

    # Weighed recently — no need to ask
    return None


# ------------------------------------------------------------------
# Menstrual Cycle-specific evaluator (code guards + LLM)
# ------------------------------------------------------------------


def _evaluate_menstrual_cycle(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
    shared_text: str,
) -> Optional[QuestionIntent]:
    """Menstrual cycle module: code-driven guards + LLM for nuanced decision.

    Code checks eligibility (gender, active cycle, not already asked today),
    then builds rich context and hands to the LLM for the final decision on
    whether and what to ask.
    """
    # --- Gender gate: only female users ---
    user_gender = getattr(shared_ctx.user_profile, "gender", None)
    if user_gender and user_gender != "female":
        return None

    # --- No cycle data in memory → skip (user hasn't opted in) ---
    mem = _find_module_memory("menstrual_cycle", module_memories)
    if not mem:
        return None

    current_cycle = getattr(mem, "current_cycle", None)
    if not current_cycle:
        return None

    # Need at least a started date to know there's an active cycle
    if not current_cycle.started:
        return None

    # --- Already asked and answered today? ---
    asked_modules_today = {
        q.related_module
        for q in shared_ctx.call_context.questions_asked_today
        if q.related_module and q.user_answered
    }
    if "menstrual_cycle" in asked_modules_today:
        return None

    # --- Build rich module data for the LLM ---
    module_data = _build_menstrual_cycle_module_data(
        mem, current_cycle, recent_events
    )

    # --- Hand to LLM ---
    return _call_llm_for_module(
        "menstrual_cycle", module_data, shared_ctx, shared_text
    )


def _build_menstrual_cycle_module_data(
    mem: Any,
    current_cycle: Any,
    recent_events: dict[str, list[dict[str, Any]]],
) -> str:
    """Build context block for the menstrual cycle LLM prompt."""
    parts: list[str] = []

    # Current cycle state
    parts.append("=== CURRENT CYCLE STATE ===")
    if current_cycle.cycle_id:
        parts.append(f"Cycle ID: {current_cycle.cycle_id}")
    if current_cycle.current_day is not None:
        parts.append(f"Current day: {current_cycle.current_day}")
    if current_cycle.current_phase:
        phase = current_cycle.current_phase
        if hasattr(phase, "value"):
            phase = phase.value
        parts.append(f"Current phase: {phase}")
    if current_cycle.started:
        started = _to_local_ymd(current_cycle.started, shared_ctx)
        parts.append(f"Cycle started: {started}")
    if current_cycle.next_period_predicted:
        predicted = _to_local_ymd(
            current_cycle.next_period_predicted, shared_ctx,
        )
        parts.append(f"Next period predicted: {predicted}")

    # Baselines
    baselines = getattr(mem, "baselines", None)
    if baselines:
        parts.append("\n=== BASELINES ===")
        if baselines.average_cycle_length:
            parts.append(f"Average cycle length: {baselines.average_cycle_length} days")
        if baselines.average_period_duration:
            parts.append(f"Average period duration: {baselines.average_period_duration} days")
        if baselines.cycle_regularity:
            reg = baselines.cycle_regularity
            if hasattr(reg, "value"):
                reg = reg.value
            parts.append(f"Regularity: {reg}")
        if baselines.typical_cycle_start_day:
            parts.append(f"Typical start day of month: {baselines.typical_cycle_start_day}")

        # Typical symptoms by phase
        symptoms_by_phase = getattr(baselines, "typical_symptoms_by_phase", {})
        if symptoms_by_phase:
            parts.append("\nTypical symptoms by phase:")
            for phase_name, symptom_list in symptoms_by_phase.items():
                if symptom_list:
                    symptom_strs = []
                    for s in symptom_list:
                        if isinstance(s, dict):
                            name = s.get("symptom", "")
                            sev = s.get("avg_severity", "")
                            symptom_strs.append(f"{name} ({sev}/10)")
                        else:
                            sym = getattr(s, "symptom", "")
                            if hasattr(sym, "value"):
                                sym = sym.value
                            sev = getattr(s, "avg_severity", "")
                            symptom_strs.append(f"{sym} ({sev}/10)")
                    parts.append(f"  {phase_name}: {', '.join(symptom_strs)}")

        # Typical energy by phase
        energy_by_phase = getattr(baselines, "typical_energy_by_phase", {})
        if energy_by_phase:
            energy_strs = [f"{p}: {v}/10" for p, v in energy_by_phase.items()]
            parts.append(f"\nTypical energy by phase: {', '.join(energy_strs)}")

    # Events for the current cycle
    all_cycle_events = recent_events.get("MenstrualCycleEvent", [])
    cycle_id = current_cycle.cycle_id

    if cycle_id:
        cycle_events = [
            e for e in all_cycle_events
            if e.get("cycle_id") == cycle_id
        ]
    else:
        cycle_events = all_cycle_events[:10]

    if cycle_events:
        parts.append(f"\n=== EVENTS THIS CYCLE ({len(cycle_events)}) ===")
        for i, evt in enumerate(cycle_events[:10]):
            evt_parts = []
            evt_date = _to_local_ymd(evt.get("event_date"), shared_ctx)
            evt_parts.append(f"Date: {evt_date}")

            evt_type = evt.get("event_type")
            if evt_type:
                evt_parts.append(f"type: {evt_type}")
            flow = evt.get("flow_intensity")
            if flow:
                evt_parts.append(f"flow: {flow}")
            symptoms = evt.get("symptoms", [])
            if symptoms:
                sym_strs = []
                for s in symptoms:
                    if isinstance(s, dict):
                        sym_strs.append(f"{s.get('symptom', '')} ({s.get('severity', '')}/10)")
                    else:
                        sym_strs.append(str(s))
                evt_parts.append(f"symptoms: {', '.join(sym_strs)}")
            energy = evt.get("energy_level")
            if energy:
                evt_parts.append(f"energy: {energy}/10")
            mood = evt.get("mood")
            if mood:
                evt_parts.append(f"mood: {mood}")
            impact = evt.get("training_impact")
            if impact:
                evt_parts.append(f"training impact: {impact}")

            parts.append(f"  {i + 1}. {' | '.join(evt_parts)}")
    else:
        parts.append("\nNo events logged for this cycle yet.")

    # Memory notes
    notes = getattr(mem, "memory_notes", "")
    if notes:
        parts.append(f"\nMemory notes: {notes}")

    return "\n".join(parts)


# ------------------------------------------------------------------
# Shared LLM call helper (used by module-specific evaluators)
# ------------------------------------------------------------------


def _call_llm_for_module(
    module_name: str,
    module_data: str,
    shared_ctx: Any,
    shared_text: str,
    force_priority: Optional[PriorityTier] = None,
    force_hint: Optional[str] = None,
) -> Optional[QuestionIntent]:
    """Common LLM call logic for module-specific evaluators."""
    from calorify.core.llm import get_llm_provider
    from calorify.voice.question_engine.situational_prompts import MODULE_PROMPTS

    system_prompt, user_prompt_template = MODULE_PROMPTS.get(
        module_name, (None, None)
    )
    if not system_prompt or not user_prompt_template:
        logger.warning("No prompts found for situational module: %s", module_name)
        return None

    standard_rules = _build_standard_rules(module_name, shared_ctx)

    user_prompt = user_prompt_template.format(
        shared_context=shared_text,
        module_data=module_data,
        standard_rules=standard_rules,
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    llm = get_llm_provider("openai")
    result = llm.complete_structured(
        messages=messages,
        response_model=SituationalModuleDecision,
        model="gpt-5.4-mini-2026-03-17",
    )

    if isinstance(result, dict):
        decision = SituationalModuleDecision(**result)
    else:
        decision = result

    if not decision.should_ask:
        return None

    tier = force_priority or PriorityTier(min(max(decision.priority_tier, 1), 4))
    hint = force_hint or decision.memory_hint

    framing_map = {
        "confirmation": IntentFraming.CONFIRMATION,
        "open_ended": IntentFraming.OPEN_ENDED,
        "status_check": IntentFraming.STATUS_CHECK,
        "follow_up": IntentFraming.FOLLOW_UP,
    }

    return QuestionIntent(
        source=IntentSource.SITUATIONAL,
        module=module_name,
        data_needed=decision.data_needed or f"{module_name}_check",
        reason=decision.reason,
        priority_tier=tier,
        framing=framing_map.get(decision.framing, IntentFraming.OPEN_ENDED),
        memory_hint=hint,
    )


# ------------------------------------------------------------------
# Module data builder
# ------------------------------------------------------------------


def _build_module_data(
    module_name: str,
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
) -> str:
    """Build the context data block for a single module."""
    parts: list[str] = []

    # Module memory
    mem = _find_module_memory(module_name, module_memories)
    if mem:
        notes = getattr(mem, "memory_notes", "")
        if notes:
            parts.append(f"Memory notes: {notes}")

        baselines = getattr(mem, "baselines", None)
        if baselines:
            baseline_str = _format_baselines(baselines)
            if baseline_str:
                parts.append(f"Baselines: {baseline_str}")

        templates = getattr(mem, "templates", None)
        if templates:
            template_str = _format_templates(templates)
            if template_str:
                parts.append(f"Templates: {template_str}")

        # Include recent_mentions if available
        mentions = getattr(mem, "recent_mentions", None)
        if mentions:
            mentions_str = _format_recent_mentions(mentions)
            if mentions_str:
                parts.append(f"Recent mentions: {mentions_str}")
    else:
        parts.append("No module memory available.")

    # All recent events for this module (not just the last one)
    module_events = _find_module_events(module_name, recent_events)
    if module_events:
        parts.append(f"\nRecent events ({len(module_events)}):")
        for i, evt in enumerate(module_events[:10]):  # Cap at 10
            evt_str = _format_event(evt, module_name, shared_ctx)
            parts.append(f"  {i + 1}. {evt_str}")
    else:
        parts.append("\nNo recent events for this module.")

    return "\n".join(parts)


def _build_standard_rules(module_name: str, shared_ctx: Any) -> str:
    """Build the standard rules block appended to every module prompt."""
    rules = [
        "RULES:",
        "- Only recommend asking if there is a genuine data gap RIGHT NOW.",
        "- Pay attention to the shared context above — check what has already been "
        "logged today, what questions were already asked today, and what topics "
        "were discussed or dismissed.",
        "- If this module was already asked about and answered in a previous call "
        "today, do NOT ask again unless new circumstances have emerged.",
        "- If this module appears in the denied/dismissed list, do NOT ask about it.",
        "- Consider time of day — is this the right time to ask about this module?",
        "",
        "RESPONSE FORMAT:",
        "- should_ask: true/false — whether to ask about this module",
        "- reason: why you decided yes or no (1-2 sentences)",
        "- data_needed: what specific data point you want to collect "
        f'(e.g., "{module_name}_level", "{module_name}_status")',
        "- priority_tier: 1 (Critical), 2 (High), 3 (Medium), 4 (Low)",
        '- framing: "confirmation" | "open_ended" | "status_check" | "follow_up"',
        "- memory_hint: brief context for the conversation AI about why this "
        "question matters (e.g., 'user trained hard yesterday, check recovery')",
    ]
    return "\n".join(rules)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _filter_events_for_date(
    events: list[dict[str, Any]],
    date_str: str,
    shared_ctx: Any,
) -> list[dict[str, Any]]:
    """Filter events to a specific date string (YYYY-MM-DD) in the user's
    local timezone.

    ``date_str`` is expected to be a user-local calendar day (matching
    ``shared_ctx.time_session.date``), and each event's ``event_date``
    (stored as a UTC instant) is converted to the same local zone before
    comparison. Without the conversion, events logged after local
    midnight for non-UTC users would be misattributed to the wrong day.
    """
    result = []
    for evt in events:
        evt_date = evt.get("event_date")
        if evt_date is None:
            continue
        if isinstance(evt_date, datetime):
            if _to_local_ymd(evt_date, shared_ctx) == date_str:
                result.append(evt)
        elif str(evt_date)[:10] == date_str:
            result.append(evt)
    return result


def _find_module_memory(module_name: str, memories: dict[Any, Any]) -> Any:
    """Find memory for a module by name."""
    for key, mem in memories.items():
        key_str = key.value if hasattr(key, "value") else str(key)
        if key_str == module_name:
            return mem
    return None


def _find_module_events(
    module_name: str,
    recent_events: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Find all recent events for a module."""
    parts = module_name.split("_")
    pascal = "".join(p.capitalize() for p in parts)
    candidates = [f"{pascal}Event", f"{pascal}Checkin"]
    for candidate in candidates:
        events = recent_events.get(candidate, [])
        if events:
            return events
    return []


def _format_event(evt: dict[str, Any], module_name: str, shared_ctx: Any) -> str:
    """Format a single event into a compact string (user-local timestamps)."""
    evt_date = _to_local_ymd_hm(evt.get("event_date"), shared_ctx)
    parts = [f"Date: {evt_date}"]

    # Include all non-internal fields
    skip_keys = {"_id", "user_id", "conversation_id", "event_date", "created_at", "updated_at"}
    for key, val in evt.items():
        if key in skip_keys or val is None:
            continue
        parts.append(f"{key}: {val}")

    return " | ".join(parts)


def _format_baselines(baselines: Any) -> str:
    """Format baselines into a compact string for the LLM prompt."""
    if isinstance(baselines, dict):
        items = [f"{k}: {v}" for k, v in baselines.items() if v is not None and k != "last_calculated"]
        return ", ".join(items) if items else ""

    parts = []
    for field_name in dir(baselines):
        if field_name.startswith("_") or field_name == "last_calculated":
            continue
        try:
            val = getattr(baselines, field_name)
            if val is not None and not callable(val):
                if hasattr(val, "value"):
                    val = val.value
                parts.append(f"{field_name}: {val}")
        except Exception:
            continue
    return ", ".join(parts) if parts else ""


def _format_templates(templates: Any) -> str:
    """Format templates into a compact string for the LLM prompt."""
    if isinstance(templates, dict):
        items = [f"{k}: {v}" for k, v in templates.items() if v is not None]
        return ", ".join(items[:5]) if items else ""

    parts = []
    for field_name in dir(templates):
        if field_name.startswith("_"):
            continue
        try:
            val = getattr(templates, field_name)
            if val is not None and not callable(val) and val != [] and val != {}:
                parts.append(f"{field_name}: present")
        except Exception:
            continue
    return ", ".join(parts[:5]) if parts else ""


def _format_recent_mentions(mentions: Any) -> str:
    """Format recent_mentions into a compact string."""
    if isinstance(mentions, list):
        items = []
        for m in mentions[:5]:
            if isinstance(m, dict):
                text = m.get("text") or m.get("mention") or str(m)
                items.append(text)
            else:
                items.append(str(m))
        return "; ".join(items) if items else ""
    return str(mentions) if mentions else ""


# ------------------------------------------------------------------
# Register module-specific evaluators
# ------------------------------------------------------------------

_MODULE_EVALUATORS["energy"] = _evaluate_energy
_MODULE_EVALUATORS["mental_state"] = _evaluate_mental_state
_MODULE_EVALUATORS["recovery"] = _evaluate_recovery
_MODULE_EVALUATORS["illness"] = _evaluate_illness
_MODULE_EVALUATORS["injury"] = _evaluate_injury
_MODULE_EVALUATORS["hunger_satiety"] = _evaluate_hunger_satiety
_MODULE_EVALUATORS["body_composition"] = _evaluate_body_composition
_MODULE_EVALUATORS["menstrual_cycle"] = _evaluate_menstrual_cycle
