"""
Pattern tracking -- Phase 1b.

LLM-based evaluation of active patterns. For each active pattern instance,
makes an independent LLM call with focused context to determine whether a
question needs to be asked in the upcoming conversation.

All four pattern types are handled: simple_direct, multi_day_sequence,
cyclical, and long_term_trend.

Calls run in parallel (one per active pattern) for minimal latency.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.question_engine.pattern_tracking_prompts import (
    CONVERSATION_ENTRY,
    CYCLICAL_CONTEXT_SECTION,
    CYCLICAL_SECTION,
    DAILY_LOG_ENTRY,
    LONG_TERM_TREND_SECTION,
    MULTI_DAY_SEQUENCE_SECTION,
    SEQUENCE_PROGRESS_SECTION,
    SIMPLE_DIRECT_SECTION,
    SURFACING_HISTORY_ENTRY,
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
)
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)
from calorify.voice.question_engine.shared_context import format_shared_context_for_prompt

logger = logging.getLogger(__name__)

# Maximum concurrent LLM calls for pattern evaluation
_MAX_PARALLEL = 10


# ------------------------------------------------------------------
# LLM response model
# ------------------------------------------------------------------


class PatternQuestionDecision(BaseModel):
    should_ask: bool = False
    module: str = ""
    data_needed: str = ""
    reason: str = ""
    priority_tier: int = 3
    framing: str = "open_ended"
    memory_hint: str = ""


class PatternTrackingResponse(BaseModel):
    decision: PatternQuestionDecision = Field(
        default_factory=PatternQuestionDecision
    )


# ------------------------------------------------------------------
# Main entry point
# ------------------------------------------------------------------


def check_pattern_data_points(
    active_patterns: list[Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Generate intents for data points needed by active patterns.

    Each active pattern is evaluated independently via a parallel LLM call.
    """
    if not active_patterns:
        return []

    # Fetch pattern definitions for all active instances
    pattern_defs = _fetch_pattern_definitions(active_patterns, shared_ctx)

    # Fetch last conversation day context once (shared across all calls)
    last_conv_context = _fetch_last_conversation_day(shared_ctx)

    # Build shared context text once
    shared_text = format_shared_context_for_prompt(shared_ctx)

    # Run LLM calls in parallel
    intents: list[QuestionIntent] = []
    tasks: list[dict[str, Any]] = []

    for instance in active_patterns:
        pattern_id = (
            instance.pattern_id
            if hasattr(instance, "pattern_id")
            else instance.get("pattern_id", "")
        )
        pattern_def = pattern_defs.get(pattern_id)
        if not pattern_def:
            logger.warning("No pattern definition found for %s", pattern_id)
            continue

        # Filter events to only modules involved in this pattern
        modules = _get_modules_involved(pattern_def)
        relevant_events = _filter_events_for_modules(modules, recent_events)

        tasks.append({
            "instance": instance,
            "pattern_def": pattern_def,
            "relevant_events": relevant_events,
            "shared_text": shared_text,
            "last_conv_context": last_conv_context,
        })

    if not tasks:
        return []

    with ThreadPoolExecutor(max_workers=min(len(tasks), _MAX_PARALLEL)) as executor:
        futures = {
            executor.submit(_evaluate_single_pattern, task): task
            for task in tasks
        }

        for future in as_completed(futures):
            task = futures[future]
            try:
                result = future.result()
                if result:
                    intents.append(result)
            except Exception:
                pid = _safe_get(task["instance"], "pattern_id", "unknown")
                logger.warning(
                    "Pattern tracking LLM call failed for %s", pid,
                    exc_info=True,
                )

    return intents


# ------------------------------------------------------------------
# Single pattern evaluation
# ------------------------------------------------------------------


def _evaluate_single_pattern(task: dict[str, Any]) -> Optional[QuestionIntent]:
    """Run LLM evaluation for a single active pattern instance."""
    instance = task["instance"]
    pattern_def = task["pattern_def"]
    relevant_events = task["relevant_events"]
    shared_text = task["shared_text"]
    last_conv_context = task["last_conv_context"]

    prompt = _build_prompt(
        instance, pattern_def, relevant_events, shared_text, last_conv_context
    )

    from calorify.core.llm import get_llm_provider

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    llm = get_llm_provider("openai")
    result = llm.complete_structured(
        messages=messages,
        response_model=PatternTrackingResponse,
        model="gpt-5.4-mini-2026-03-17",
    )

    # Parse response — complete_structured returns a Pydantic model, not a dict
    d = result.decision

    if not d.should_ask:
        return None

    tier = PriorityTier(min(max(d.priority_tier, 1), 4))
    framing_map = {
        "confirmation": IntentFraming.CONFIRMATION,
        "open_ended": IntentFraming.OPEN_ENDED,
        "status_check": IntentFraming.STATUS_CHECK,
        "follow_up": IntentFraming.FOLLOW_UP,
    }

    pattern_id = _safe_get(pattern_def, "pattern_id", "")

    return QuestionIntent(
        source=IntentSource.PATTERN_DATA_POINT,
        module=d.module,
        data_needed=d.data_needed or f"{d.module}_pattern_check",
        reason=d.reason,
        priority_tier=tier,
        framing=framing_map.get(d.framing, IntentFraming.OPEN_ENDED),
        related_pattern_id=pattern_id,
        memory_hint=d.memory_hint or None,
    )


# ------------------------------------------------------------------
# Prompt building
# ------------------------------------------------------------------


def _build_prompt(
    instance: Any,
    pattern_def: Any,
    relevant_events: dict[str, list[dict[str, Any]]],
    shared_text: str,
    last_conv_context: str,
) -> str:
    """Build the full user prompt for a single pattern evaluation."""
    # Pattern definition fields
    pattern_type = _safe_get(pattern_def, "pattern_type", "unknown")
    if hasattr(pattern_type, "value"):
        pattern_type = pattern_type.value

    confidence = _safe_get(pattern_def, "confidence", "unknown")
    if hasattr(confidence, "value"):
        confidence = confidence.value

    state = _safe_get(pattern_def, "state", "unknown")
    if hasattr(state, "value"):
        state = state.value

    # Type-specific section
    type_specific_section = _build_type_specific_section(pattern_def, pattern_type)

    # Surfacing rules
    wts = _safe_get(pattern_def, "when_to_surface", None)
    surface_timing = _enum_val(getattr(wts, "timing", "")) if wts else "unknown"
    surface_frequency = _enum_val(getattr(wts, "frequency", "")) if wts else "unknown"
    min_confidence = _enum_val(getattr(wts, "minimum_confidence", "")) if wts else "unknown"
    surface_channel = _enum_val(getattr(wts, "channel", "")) if wts else "unknown"

    # Statistics
    stats = _safe_get(pattern_def, "statistics", None)
    times_detected = getattr(stats, "times_detected", 0) if stats else 0
    times_confirmed = getattr(stats, "times_confirmed", 0) if stats else 0
    confirmation_rate = getattr(stats, "confirmation_rate", 0.0) if stats else 0.0

    # Guidance texts
    warning_text = _safe_get(pattern_def, "warning_text", "None")
    suggestion_text = _safe_get(pattern_def, "suggestion_text", "None")
    encouragement_text = _safe_get(pattern_def, "encouragement_text", "None")
    insight_text = _safe_get(pattern_def, "insight_text", "None")

    # Active instance fields
    relevance_window = _safe_get(instance, "relevance_window", None)
    window_start = getattr(relevance_window, "start_date", "N/A") if relevance_window else "N/A"
    window_end = getattr(relevance_window, "end_date", "N/A") if relevance_window else "N/A"
    window_total_days = getattr(relevance_window, "total_days", "N/A") if relevance_window else "N/A"
    window_current_day = getattr(relevance_window, "current_day", "N/A") if relevance_window else "N/A"
    window_current_phase = getattr(relevance_window, "current_phase", "N/A") if relevance_window else "N/A"

    # Daily logs
    daily_logs_section = _build_daily_logs_section(instance)

    # Surfacing history
    surfacing_history_section = _build_surfacing_history_section(instance)

    # Sequence progress (multi_day_sequence only)
    sequence_progress_section = _build_sequence_progress_section(instance)

    # Cyclical context (cyclical only)
    cyclical_context_section = _build_cyclical_context_section(instance)

    # Recent events
    recent_events_section = _format_recent_events(relevant_events)

    instance_status = _safe_get(instance, "status", "unknown")
    if hasattr(instance_status, "value"):
        instance_status = instance_status.value

    outcome_status = _safe_get(instance, "outcome_status", "pending")
    if hasattr(outcome_status, "value"):
        outcome_status = outcome_status.value

    return USER_PROMPT_TEMPLATE.format(
        shared_context=shared_text,
        pattern_id=_safe_get(pattern_def, "pattern_id", ""),
        pattern_name=_safe_get(pattern_def, "pattern_name", ""),
        pattern_type=pattern_type,
        pattern_description=_safe_get(pattern_def, "pattern_description", ""),
        modules_involved=", ".join(_get_modules_involved(pattern_def)),
        confidence=confidence,
        state=state,
        type_specific_section=type_specific_section,
        surface_timing=surface_timing,
        surface_frequency=surface_frequency,
        min_confidence=min_confidence,
        surface_channel=surface_channel,
        times_detected=times_detected,
        times_confirmed=times_confirmed,
        confirmation_rate=confirmation_rate,
        warning_text=warning_text or "None",
        suggestion_text=suggestion_text or "None",
        encouragement_text=encouragement_text or "None",
        insight_text=insight_text or "None",
        instance_id=_safe_get(instance, "instance_id", ""),
        triggered_at=_safe_get(instance, "triggered_at", "N/A"),
        instance_status=instance_status,
        outcome_status=outcome_status,
        window_start=window_start,
        window_end=window_end,
        window_total_days=window_total_days,
        window_current_day=window_current_day,
        window_current_phase=window_current_phase,
        daily_logs_section=daily_logs_section or "No daily logs yet.",
        surfacing_history_section=surfacing_history_section or "Never surfaced.",
        sequence_progress_section=sequence_progress_section,
        cyclical_context_section=cyclical_context_section,
        recent_events_section=recent_events_section or "No recent events for involved modules.",
        last_conversation_section=last_conv_context or "No previous conversations found.",
    )


def _build_type_specific_section(pattern_def: Any, pattern_type: str) -> str:
    """Build the type-specific data section of the prompt."""
    if pattern_type == "simple_direct":
        data = _safe_get(pattern_def, "simple_direct_data", None)
        if not data:
            return "--- Simple Direct Data ---\nNo data available."
        return SIMPLE_DIRECT_SECTION.format(
            trigger_module=_safe_get(data, "trigger_module", ""),
            trigger_condition=_safe_get(data, "trigger_condition", ""),
            outcome_module=_safe_get(data, "outcome_module", ""),
            expected_outcome=_safe_get(data, "expected_outcome", ""),
            typical_delay=_safe_get(data, "typical_delay", ""),
            strength=_safe_get(data, "strength", ""),
        )

    elif pattern_type == "multi_day_sequence":
        data = _safe_get(pattern_def, "multi_day_sequence_data", None)
        if not data:
            return "--- Multi-Day Sequence Data ---\nNo data available."
        steps = _safe_get(data, "sequence_steps", [])
        steps_text = ""
        for step in steps:
            day = _safe_get(step, "day", "?")
            module = _safe_get(step, "module", "?")
            expected = _safe_get(step, "expected_event", "?")
            is_trigger = _safe_get(step, "is_trigger", False)
            trigger_label = " [TRIGGER]" if is_trigger else ""
            steps_text += f"  Day {day}: {module} — {expected}{trigger_label}\n"
        return MULTI_DAY_SEQUENCE_SECTION.format(
            total_days=_safe_get(data, "total_days", 0),
            cascade_probability=_safe_get(data, "cascade_probability", 0.0),
            critical_break_points=_safe_get(data, "critical_break_points", []),
            sequence_steps=steps_text.rstrip(),
        )

    elif pattern_type == "cyclical":
        data = _safe_get(pattern_def, "cyclical_data", None)
        if not data:
            return "--- Cyclical Data ---\nNo data available."
        cdr = _safe_get(data, "cycle_day_range", None)
        return CYCLICAL_SECTION.format(
            cycle_type=_safe_get(data, "cycle_type", ""),
            phase_or_period=_safe_get(data, "phase_or_period", ""),
            expected_pattern=_safe_get(data, "expected_pattern", ""),
            cycle_day_start=getattr(cdr, "start", "?") if cdr else "?",
            cycle_day_end=getattr(cdr, "end", "?") if cdr else "?",
            recurrence_rate=_safe_get(data, "recurrence_rate", 0.0),
        )

    elif pattern_type == "long_term_trend":
        data = _safe_get(pattern_def, "long_term_trend_data", None)
        if not data:
            return "--- Long-Term Trend Data ---\nNo data available."
        return LONG_TERM_TREND_SECTION.format(
            metric=_safe_get(data, "metric", ""),
            module=_safe_get(data, "module", ""),
            direction=_safe_get(data, "direction", ""),
            rate_of_change=_safe_get(data, "rate_of_change", ""),
            time_window_days=_safe_get(data, "time_window_days", 0),
            start_value=_safe_get(data, "start_value", 0),
            current_value=_safe_get(data, "current_value", 0),
            target_value=_safe_get(data, "target_value", "None"),
        )

    return ""


def _build_daily_logs_section(instance: Any) -> str:
    """Format daily logs from the active pattern instance."""
    logs = _safe_get(instance, "daily_logs", [])
    if not logs:
        return ""

    parts: list[str] = []
    for log in logs:
        events = _safe_get(log, "events_logged", [])
        events_summary = "None"
        if events:
            event_strs = []
            for evt in events:
                mod = _safe_get(evt, "module", "?")
                rel = _safe_get(evt, "relevance", "?")
                ts = _safe_get(evt, "timestamp", "")
                if hasattr(ts, "strftime"):
                    ts = ts.strftime("%Y-%m-%d %H:%M")
                event_strs.append(f"{mod} ({rel}) at {ts}")
            events_summary = "; ".join(event_strs)

        questions = _safe_get(log, "questions_asked", [])
        questions_summary = "None"
        if questions:
            q_strs = []
            for q in questions:
                q_text = _safe_get(q, "question_text", "?")
                answer = _safe_get(q, "user_answer", "no answer")
                q_strs.append(f'"{q_text}" → "{answer}"')
            questions_summary = "; ".join(q_strs)

        cal_date = _safe_get(log, "calendar_date", "")
        if hasattr(cal_date, "strftime"):
            cal_date = cal_date.strftime("%Y-%m-%d")

        parts.append(DAILY_LOG_ENTRY.format(
            day_number=_safe_get(log, "day_number", "?"),
            calendar_date=cal_date,
            day_status=_safe_get(log, "day_status", "unknown"),
            events_summary=events_summary,
            questions_summary=questions_summary,
            notes=_safe_get(log, "notes", "None"),
        ))

    return "\n".join(parts)


def _build_surfacing_history_section(instance: Any) -> str:
    """Format surfacing history from the active pattern instance."""
    history = _safe_get(instance, "surfacing_history", [])
    if not history:
        return ""

    parts: list[str] = []
    for entry in history:
        surfaced_at = _safe_get(entry, "surfaced_at", "")
        if hasattr(surfaced_at, "strftime"):
            surfaced_at = surfaced_at.strftime("%Y-%m-%d %H:%M")

        parts.append(SURFACING_HISTORY_ENTRY.format(
            day_number=_safe_get(entry, "day_number", "?"),
            surfaced_at=surfaced_at,
            channel=_safe_get(entry, "channel", "?"),
            guidance_type=_safe_get(entry, "guidance_type", "?"),
            text_surfaced=_safe_get(entry, "text_surfaced", ""),
            user_reaction=_safe_get(entry, "user_reaction", "unknown"),
            user_action_details=_safe_get(entry, "user_action_details", "None"),
        ))

    return "\n".join(parts)


def _build_sequence_progress_section(instance: Any) -> str:
    """Format sequence progress (multi_day_sequence only)."""
    progress = _safe_get(instance, "sequence_progress", None)
    if not progress:
        return ""

    expected = _safe_get(progress, "expected_sequence", [])
    steps_detail = ""
    for step in expected:
        day = _safe_get(step, "day", "?")
        conditions = _safe_get(step, "expected_conditions", [])
        met = _safe_get(step, "conditions_met", [])
        completed = _safe_get(step, "day_completed", False)
        status = "COMPLETED" if completed else "PENDING"
        steps_detail += (
            f"  Day {day}: Expected: {conditions} | Met: {met} | {status}\n"
        )

    return SEQUENCE_PROGRESS_SECTION.format(
        sequence_intact=_safe_get(progress, "sequence_intact", "unknown"),
        deviation_day=_safe_get(progress, "deviation_day", "None"),
        deviation_reason=_safe_get(progress, "deviation_reason", "None"),
        steps_detail=steps_detail.rstrip(),
    )


def _build_cyclical_context_section(instance: Any) -> str:
    """Format cyclical context (cyclical only)."""
    ctx = _safe_get(instance, "cyclical_context", None)
    if not ctx:
        return ""

    return CYCLICAL_CONTEXT_SECTION.format(
        cycle_type=_safe_get(ctx, "cycle_type", ""),
        cycle_day_current=_safe_get(ctx, "cycle_day_current", "?"),
        phase=_safe_get(ctx, "phase", "?"),
        cycle_day_start=_safe_get(ctx, "cycle_day_start", "?"),
        cycle_day_end=_safe_get(ctx, "cycle_day_end", "?"),
    )


# ------------------------------------------------------------------
# Data fetching
# ------------------------------------------------------------------


def _fetch_pattern_definitions(
    active_patterns: list[Any], shared_ctx: Any
) -> dict[str, Any]:
    """Fetch Pattern documents for all active pattern instances.

    Returns a dict mapping pattern_id -> Pattern document.
    """
    db = shared_ctx.db
    if db is None:
        # If no DB, try to use pattern objects directly (they may already
        # be full Pattern documents passed in from the engine)
        result = {}
        for p in active_patterns:
            pid = _safe_get(p, "pattern_id", "")
            if pid:
                result[pid] = p
        return result

    pattern_ids = []
    for p in active_patterns:
        pid = _safe_get(p, "pattern_id", "")
        if pid:
            pattern_ids.append(pid)

    if not pattern_ids:
        return {}

    try:
        docs = list(
            db["Pattern"].find({
                "pattern_id": {"$in": pattern_ids},
            })
        )
        return {doc["pattern_id"]: _wrap_dict(doc) for doc in docs}
    except Exception:
        logger.warning("Failed to fetch pattern definitions", exc_info=True)
        # Fall back to using the active pattern objects themselves
        result = {}
        for p in active_patterns:
            pid = _safe_get(p, "pattern_id", "")
            if pid:
                result[pid] = p
        return result


def _fetch_last_conversation_day(shared_ctx: Any) -> str:
    """Fetch all conversations from the last day the user had a conversation.

    Returns a formatted string for the LLM prompt.
    """
    db = shared_ctx.db
    user_id = shared_ctx.user_id
    if db is None or not user_id:
        return ""

    try:
        # Find the most recent conversation
        last_conv = db["Conversation"].find_one(
            {"user_id": user_id, "status": {"$in": ["completed", "active"]}},
            sort=[("started_at", -1)],
        )
        if not last_conv:
            return ""

        last_started = last_conv.get("started_at")
        if not last_started or not hasattr(last_started, "date"):
            return ""

        last_date = last_started.date()

        # Fetch all conversations from that date
        from datetime import timedelta

        day_start = datetime.combine(last_date, datetime.min.time()).replace(
            tzinfo=timezone.utc
        )
        day_end = day_start + timedelta(days=1)

        convs = list(
            db["Conversation"].find({
                "user_id": user_id,
                "started_at": {"$gte": day_start, "$lt": day_end},
            }).sort("started_at", 1)
        )

        if not convs:
            return ""

        parts: list[str] = []
        parts.append(f"Last conversation date: {last_date.isoformat()}")
        parts.append(f"Number of conversations that day: {len(convs)}")

        for i, conv in enumerate(convs, 1):
            started = conv.get("started_at", "")
            if hasattr(started, "strftime"):
                started = started.strftime("%Y-%m-%d %H:%M")

            status = conv.get("status", "unknown")
            duration = conv.get("duration_minutes", "?")

            # Topics discussed
            metrics = conv.get("metrics", {}) or {}
            topics = metrics.get("topics_discussed", [])
            topics_str = ", ".join(topics) if topics else "None"

            # Pattern-related questions
            pre_ctx = conv.get("pre_conversation_context", {}) or {}
            questions = pre_ctx.get("questions_generated", [])
            pattern_qs = []
            for q in questions:
                if q.get("related_pattern_id") and q.get("was_asked"):
                    answer_status = "answered" if q.get("user_answered") else "unanswered"
                    pattern_qs.append(
                        f'"{q.get("question_text", "?")}" ({answer_status})'
                    )
            pattern_qs_str = "; ".join(pattern_qs) if pattern_qs else "None"

            # Transcript (full — voice conversations are short enough)
            transcript = conv.get("transcript", {}) or {}
            full_text = transcript.get("full_text", "")
            transcript_summary = full_text if full_text else "No transcript available"

            parts.append(CONVERSATION_ENTRY.format(
                sequence=i,
                started_at=started,
                status=status,
                duration_min=duration,
                topics=topics_str,
                pattern_questions=pattern_qs_str,
                transcript_summary=transcript_summary,
            ))

        return "\n".join(parts)

    except Exception:
        logger.warning("Failed to fetch last conversation day", exc_info=True)
        return ""


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _get_modules_involved(pattern_def: Any) -> list[str]:
    """Extract modules_involved as a list of strings."""
    modules = _safe_get(pattern_def, "modules_involved", [])
    result = []
    for m in modules:
        if hasattr(m, "value"):
            result.append(m.value)
        else:
            result.append(str(m))
    return result


def _filter_events_for_modules(
    modules: list[str],
    recent_events: dict[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """Filter recent_events to only include events from the specified modules."""
    result: dict[str, list[dict[str, Any]]] = {}
    for module_name in modules:
        # Map module name to collection name
        parts = module_name.split("_")
        pascal = "".join(p.capitalize() for p in parts)
        candidates = [
            f"{pascal}Event",
            f"{pascal}Checkin",
            "CalorieEvent" if module_name == "nutrition" else None,
        ]
        for candidate in candidates:
            if candidate and candidate in recent_events:
                result[candidate] = recent_events[candidate]
    return result


def _format_recent_events(
    events: dict[str, list[dict[str, Any]]],
) -> str:
    """Format recent events into a readable string for the LLM prompt."""
    if not events:
        return ""

    parts: list[str] = []
    for collection, event_list in events.items():
        if not event_list:
            continue
        parts.append(f"\n--- {collection} ({len(event_list)} events) ---")
        for evt in event_list[:20]:  # Cap at 20 events per collection
            evt_date = evt.get("event_date", "")
            if hasattr(evt_date, "strftime"):
                evt_date = evt_date.strftime("%Y-%m-%d %H:%M")

            # Include key fields, skip internal ones
            fields = []
            skip_keys = {"_id", "user_id", "conversation_id", "created_at",
                         "updated_at", "module", "event_date"}
            for key, val in evt.items():
                if key in skip_keys or val is None:
                    continue
                if hasattr(val, "value"):
                    val = val.value
                # Truncate long values
                val_str = str(val)
                if len(val_str) > 100:
                    val_str = val_str[:100] + "..."
                fields.append(f"{key}={val_str}")

            fields_str = ", ".join(fields[:15])  # Cap fields per event
            parts.append(f"  [{evt_date}] {fields_str}")

    return "\n".join(parts)


def _safe_get(obj: Any, attr: str, default: Any = None) -> Any:
    """Get attribute from object or dict safely."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def _enum_val(val: Any) -> str:
    """Extract string value from potential enum."""
    if val is None:
        return "unknown"
    if hasattr(val, "value"):
        return val.value
    return str(val)


class _DictWrapper:
    """Wrap a dict to allow attribute access (for DB documents)."""

    def __init__(self, d: dict[str, Any]) -> None:
        self._d = d

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            return super().__getattribute__(name)
        val = self._d.get(name)
        if isinstance(val, dict):
            return _DictWrapper(val)
        if isinstance(val, list):
            return [_DictWrapper(v) if isinstance(v, dict) else v for v in val]
        return val


def _wrap_dict(d: dict[str, Any]) -> _DictWrapper:
    """Wrap a dict for attribute-style access."""
    return _DictWrapper(d)
