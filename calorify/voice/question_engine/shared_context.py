"""
Shared context block builder.

Builds the context block that is prepended to every LLM call in the
question engine -- time of day, call sequence, user profile, health
status, today's logged events, etc.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Models
# ------------------------------------------------------------------


class TimeSession(BaseModel):
    current_time: str = ""
    day_name: str = ""
    date: str = ""
    hour: int = 0
    minutes_since_midnight: int = 0
    day_of_month: int = 1
    month: int = 1


class QuestionsAskedToday(BaseModel):
    """A question that was asked in an earlier call today."""
    question_text: str = ""
    related_module: Optional[str] = None
    user_answered: bool = False


class DismissedTopic(BaseModel):
    """A topic/pattern the user dismissed in a recent conversation."""
    topic: str = ""
    pattern_id: Optional[str] = None
    reaction: str = ""  # "dismissed" | "skipped"


class CallContext(BaseModel):
    call_sequence: int = 1
    topics_discussed_today: list[str] = Field(default_factory=list)
    questions_asked_today: list[QuestionsAskedToday] = Field(default_factory=list)
    dismissed_topics: list[DismissedTopic] = Field(default_factory=list)
    denied_modules_today: list[str] = Field(default_factory=list)
    time_since_last: Optional[timedelta] = None
    mode: str = "standard"
    is_first_call_today: bool = True


class UserProfileContext(BaseModel):
    preferred_name: Optional[str] = None
    primary_goal: Optional[str] = None
    current_focus: list[str] = Field(default_factory=list)
    tone_preference: Optional[str] = None
    detail_level: Optional[str] = None
    gender: Optional[str] = None
    timezone: Optional[str] = None
    data_history_depth_days: int = 0
    data_history_depth: str = "new"  # "new" (<7d) | "building" (7-30d) | "established" (30+d)


class ActiveIllnessInfo(BaseModel):
    illness_type: str = "unknown"
    severity: str = "unknown"
    day_number: Optional[int] = None

    def __str__(self) -> str:
        return f"{self.illness_type} ({self.severity})"


class ActiveInjuryInfo(BaseModel):
    body_part: str = "unknown"
    pain_level: Optional[int] = None
    status: str = "active"

    def __str__(self) -> str:
        return f"{self.body_part} (pain {self.pain_level}/10)"


class HealthStatus(BaseModel):
    active_illness: Optional[ActiveIllnessInfo] = None
    active_injury: Optional[ActiveInjuryInfo] = None


class EventsSummary(BaseModel):
    today_event_counts: dict[str, int] = Field(default_factory=dict)
    today_modules_logged: list[str] = Field(default_factory=list)
    total_events_today: int = 0
    summary: str = ""  # e.g., "Breakfast logged at 8:15am, 1 coffee at 7:30am"


class RecentWorkout(BaseModel):
    training_type: Optional[str] = None
    name: Optional[str] = None
    event_date: Optional[datetime] = None
    minutes_ago: Optional[int] = None


class SharedContextBlock(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    time_session: TimeSession = Field(default_factory=TimeSession)
    call_context: CallContext = Field(default_factory=CallContext)
    user_profile: UserProfileContext = Field(default_factory=UserProfileContext)
    health_status: HealthStatus = Field(default_factory=HealthStatus)
    events_summary: EventsSummary = Field(default_factory=EventsSummary)
    recent_workout: Optional[RecentWorkout] = None
    on_the_fly_insights: list[dict[str, str]] = Field(default_factory=list)
    db: Optional[Any] = None
    user_id: Optional[str] = None


# ------------------------------------------------------------------
# Builder
# ------------------------------------------------------------------


def build_shared_context(
    voice_ai_memory: Any,
    recent_events: dict[str, list[dict[str, Any]]],
    active_patterns: list[Any],
    module_memories: dict[Any, Any],
    current_time: Optional[datetime] = None,
    call_metadata: Optional[dict[str, Any]] = None,
) -> SharedContextBlock:
    """Build the shared context block used across all engine phases."""
    now = current_time or datetime.now(timezone.utc)
    meta = call_metadata or {}

    # ---- Time session ----
    user_tz = None
    if voice_ai_memory and voice_ai_memory.user_profile:
        user_tz = voice_ai_memory.user_profile.timezone
    # Use user timezone if available, otherwise UTC
    if user_tz:
        try:
            import zoneinfo
            tz = zoneinfo.ZoneInfo(user_tz)
            local_now = now.astimezone(tz)
        except Exception:
            local_now = now
    else:
        local_now = now

    time_session = TimeSession(
        current_time=local_now.strftime("%I:%M %p"),
        day_name=local_now.strftime("%A"),
        date=local_now.strftime("%Y-%m-%d"),
        hour=local_now.hour,
        minutes_since_midnight=local_now.hour * 60 + local_now.minute,
        day_of_month=local_now.day,
        month=local_now.month,
    )

    # ---- Call context ----
    db = meta.get("db")
    user_id = meta.get("user_id") or (voice_ai_memory.user_id if voice_ai_memory else None)
    call_context = _build_call_context(db, user_id, now, meta.get("mode", "standard"))

    # ---- User profile context ----
    user_profile_ctx = UserProfileContext()
    if voice_ai_memory:
        prefs = voice_ai_memory.preferences
        comm = prefs.communication if prefs else None
        goals = voice_ai_memory.goals
        profile = voice_ai_memory.user_profile

        user_profile_ctx = UserProfileContext(
            preferred_name=comm.preferred_name if comm else None,
            primary_goal=(
                goals.primary_goal.value
                if goals and goals.primary_goal and hasattr(goals.primary_goal, "value")
                else str(goals.primary_goal) if goals and goals.primary_goal else None
            ),
            current_focus=goals.current_focus if goals else [],
            tone_preference=(
                comm.tone_preference.value
                if comm and comm.tone_preference and hasattr(comm.tone_preference, "value")
                else None
            ),
            detail_level=(
                comm.detail_level.value
                if comm and comm.detail_level and hasattr(comm.detail_level, "value")
                else None
            ),
            gender=(
                profile.gender.value
                if profile and profile.gender and hasattr(profile.gender, "value")
                else None
            ),
            timezone=profile.timezone if profile else None,
            data_history_depth_days=_calc_data_depth_days(voice_ai_memory),
            data_history_depth=_categorize_data_depth(_calc_data_depth_days(voice_ai_memory)),
        )

    # ---- Health status ----
    health_status = _build_health_status(recent_events)

    # ---- Events summary (today only) ----
    events_summary = _build_events_summary(recent_events, local_now)

    # ---- Recent workout ----
    recent_workout = _build_recent_workout(recent_events, now)

    # ---- On-the-fly insights (passed through from caller) ----
    otf_insights = meta.get("on_the_fly_insights", [])

    return SharedContextBlock(
        time_session=time_session,
        call_context=call_context,
        user_profile=user_profile_ctx,
        health_status=health_status,
        events_summary=events_summary,
        recent_workout=recent_workout,
        on_the_fly_insights=otf_insights,
        db=db,
        user_id=user_id,
    )


def _build_call_context(
    db: Any, user_id: Optional[str], now: datetime, mode: str
) -> CallContext:
    """Query Conversation collection for today's calls.

    "Today" is the user's local calendar day — two calls an hour apart
    spanning local midnight must count as separate days.
    """
    ctx = CallContext(mode=mode)
    if db is None or not user_id:
        return ctx

    try:
        from calorify.app.conversation.repository import ConversationRepository
        from calorify.core.utils import user_local_day_bounds

        repo = ConversationRepository(db)
        conversations = repo.get_by_user(user_id, limit=50)

        today_start, today_end = user_local_day_bounds(user_id, db, now)
        todays_calls = []
        for c in conversations:
            if c.started_at:
                started = c.started_at
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                if today_start <= started < today_end:
                    todays_calls.append(c)

        ctx.call_sequence = len(todays_calls) + 1  # Current call is next
        ctx.is_first_call_today = len(todays_calls) == 0

        # Gather topics discussed today
        topics: list[str] = []
        for c in todays_calls:
            if c.metrics and c.metrics.topics_discussed:
                topics.extend(c.metrics.topics_discussed)
        ctx.topics_discussed_today = list(set(topics))

        # Gather questions asked today from pre_conversation snapshots
        questions_asked: list[QuestionsAskedToday] = []
        for c in todays_calls:
            if c.pre_conversation_context and c.pre_conversation_context.questions_generated:
                for q in c.pre_conversation_context.questions_generated:
                    if q.was_asked:
                        questions_asked.append(QuestionsAskedToday(
                            question_text=q.question_text,
                            related_module=q.related_module,
                            user_answered=q.user_answered,
                        ))
        ctx.questions_asked_today = questions_asked

        # Gather dismissed topics from post-conversation pattern reactions
        dismissed: list[DismissedTopic] = []
        for c in todays_calls:
            if c.post_conversation and c.post_conversation.pattern_update:
                for reaction in c.post_conversation.pattern_update.user_reactions:
                    if reaction.reaction == "dismissed":
                        dismissed.append(DismissedTopic(
                            topic=reaction.guidance_surfaced,
                            pattern_id=reaction.pattern_id,
                            reaction="dismissed",
                        ))
        # Also check for questions that were asked but not answered (skipped)
        for q in questions_asked:
            if q.user_answered is False:
                dismissed.append(DismissedTopic(
                    topic=q.question_text,
                    reaction="skipped",
                ))
        ctx.dismissed_topics = dismissed

        # Gather denied modules from today's conversations
        denied_modules: list[str] = []
        for c in todays_calls:
            if c.metrics and c.metrics.denied_modules:
                denied_modules.extend(c.metrics.denied_modules)
        ctx.denied_modules_today = list(set(denied_modules))

        # Time since last conversation (any, not just today)
        if conversations:
            last = conversations[0]
            last_time = last.ended_at or last.started_at
            if last_time:
                if last_time.tzinfo is None:
                    last_time = last_time.replace(tzinfo=timezone.utc)
                ctx.time_since_last = now - last_time

    except Exception:
        logger.warning("Failed to build call context", exc_info=True)

    return ctx


def _build_health_status(
    recent_events: dict[str, list[dict[str, Any]]],
) -> HealthStatus:
    """Scan illness/injury events for active status."""
    status = HealthStatus()

    illness_events = recent_events.get("IllnessEvent", [])
    for evt in illness_events:
        if evt.get("status") in ("onset", "active", "worsening"):
            status.active_illness = ActiveIllnessInfo(
                illness_type=evt.get("illness_type", "unknown"),
                severity=evt.get("severity", "unknown"),
                day_number=evt.get("day_number"),
            )
            break

    injury_events = recent_events.get("InjuryEvent", [])
    for evt in injury_events:
        if evt.get("status") in ("active", "new"):
            status.active_injury = ActiveInjuryInfo(
                body_part=evt.get("body_part", "unknown"),
                pain_level=evt.get("pain_level"),
                status=evt.get("status", "active"),
            )
            break

    return status


def _build_events_summary(
    recent_events: dict[str, list[dict[str, Any]]],
    local_now: datetime,
) -> EventsSummary:
    """Filter recent events to today only, count by module."""
    today = local_now.date()
    counts: dict[str, int] = {}
    summary_parts: list[str] = []

    for collection, events in recent_events.items():
        today_events = []
        for evt in events:
            evt_date = evt.get("event_date")
            if evt_date:
                evt_day = evt_date.date() if hasattr(evt_date, "date") else None
                if evt_day == today:
                    today_events.append(evt)
        if today_events:
            module_name = collection.replace("Event", "").replace("Checkin", "").replace("Action", "").lower()
            counts[module_name] = len(today_events)
            # Build summary snippet per module
            for evt in today_events:
                snippet = _event_summary_snippet(module_name, evt)
                if snippet:
                    summary_parts.append(snippet)

    total = sum(counts.values())
    return EventsSummary(
        today_event_counts=counts,
        today_modules_logged=list(counts.keys()),
        total_events_today=total,
        summary=", ".join(summary_parts) if summary_parts else "",
    )


def _event_summary_snippet(module: str, evt: dict[str, Any]) -> str:
    """Build a short summary snippet for one event."""
    time_str = ""
    evt_date = evt.get("event_date")
    if evt_date and hasattr(evt_date, "strftime"):
        time_str = f" at {evt_date.strftime('%I:%M%p').lower().lstrip('0')}"

    if module == "calorie":
        meal = evt.get("meal_type", "meal")
        return f"{meal.capitalize()} logged{time_str}"
    elif module == "training":
        t_type = evt.get("training_type") or evt.get("name") or "workout"
        return f"{t_type} logged{time_str}"
    elif module == "sleep":
        hours = evt.get("total_hours")
        return f"Sleep logged ({hours}h)" if hours else f"Sleep logged{time_str}"
    elif module == "caffeine":
        source = evt.get("source") or "caffeine"
        return f"1 {source}{time_str}"
    elif module == "supplements":
        name = evt.get("supplement_name") or evt.get("name") or "supplement"
        return f"{name}{time_str}"
    else:
        return f"{module}{time_str}"


def _build_recent_workout(
    recent_events: dict[str, list[dict[str, Any]]],
    now: datetime,
) -> Optional[RecentWorkout]:
    """Find most recent TrainingEvent, compute minutes_ago if today."""
    training = recent_events.get("TrainingEvent", [])
    if not training:
        return None

    last = training[0]
    evt_date = last.get("event_date")
    minutes_ago = None
    if evt_date and hasattr(evt_date, "date"):
        # Ensure both datetimes are timezone-aware for subtraction
        _now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        _evt = evt_date if evt_date.tzinfo else evt_date.replace(tzinfo=timezone.utc)
        delta = _now - _evt
        minutes_ago = int(delta.total_seconds() / 60)

    return RecentWorkout(
        training_type=last.get("training_type"),
        name=last.get("name") or last.get("workout_name"),
        event_date=evt_date if hasattr(evt_date, "date") else None,
        minutes_ago=minutes_ago,
    )


def _calc_data_depth_days(voice_ai_memory: Any) -> int:
    """Calculate data history depth in days from account creation."""
    try:
        created = voice_ai_memory.metadata.created_at
        if created:
            return (datetime.now(timezone.utc) - created).days
    except Exception:
        pass
    return 0


def _categorize_data_depth(days: int) -> str:
    """Categorize data depth: new (<7d), building (7-30d), established (30+d)."""
    if days < 7:
        return "new"
    elif days < 30:
        return "building"
    return "established"


# ------------------------------------------------------------------
# Prompt formatter
# ------------------------------------------------------------------


def format_shared_context_for_prompt(ctx: SharedContextBlock) -> str:
    """Format the shared context block into a readable string for LLM prompts."""
    parts = [
        "=== SHARED CONTEXT ===",
        f"Time: {ctx.time_session.current_time} ({ctx.time_session.day_name}, {ctx.time_session.date})",
        f"Call #{ctx.call_context.call_sequence} today"
        + (" (first call)" if ctx.call_context.is_first_call_today else ""),
        f"Mode: {ctx.call_context.mode}",
    ]

    if ctx.call_context.time_since_last:
        hours = ctx.call_context.time_since_last.total_seconds() / 3600
        if hours < 24:
            parts.append(f"Last conversation: {hours:.0f}h ago")
        else:
            days = hours / 24
            parts.append(f"Last conversation: {days:.1f} days ago")

    if ctx.call_context.topics_discussed_today:
        parts.append(f"Already discussed today: {', '.join(ctx.call_context.topics_discussed_today)}")

    if ctx.call_context.questions_asked_today:
        asked = [q.question_text for q in ctx.call_context.questions_asked_today[:10]]
        parts.append(f"Questions already asked today: {'; '.join(asked)}")

    if ctx.call_context.dismissed_topics:
        dismissed = [d.topic for d in ctx.call_context.dismissed_topics[:5]]
        parts.append(f"Topics dismissed/skipped today: {'; '.join(dismissed)}")

    # User profile
    if ctx.user_profile.preferred_name:
        parts.append(f"User: {ctx.user_profile.preferred_name}")
    if ctx.user_profile.gender:
        parts.append(f"Gender: {ctx.user_profile.gender}")
    if ctx.user_profile.primary_goal:
        parts.append(f"Goal: {ctx.user_profile.primary_goal}")
    if ctx.user_profile.current_focus:
        parts.append(f"Focus: {', '.join(ctx.user_profile.current_focus)}")
    if ctx.user_profile.tone_preference:
        parts.append(f"Tone: {ctx.user_profile.tone_preference}")
    if ctx.user_profile.detail_level:
        parts.append(f"Detail level: {ctx.user_profile.detail_level}")
    parts.append(f"Data history: {ctx.user_profile.data_history_depth} ({ctx.user_profile.data_history_depth_days} days)")
    if ctx.user_profile.timezone:
        parts.append(f"Timezone: {ctx.user_profile.timezone}")

    # Health status
    if ctx.health_status.active_illness:
        ill = ctx.health_status.active_illness
        day_str = f", day {ill.day_number}" if ill.day_number else ""
        parts.append(f"ACTIVE ILLNESS: {ill.illness_type} ({ill.severity}{day_str})")
    if ctx.health_status.active_injury:
        inj = ctx.health_status.active_injury
        parts.append(f"ACTIVE INJURY: {inj.body_part} (pain {inj.pain_level}/10, {inj.status})")

    # Events summary
    if ctx.events_summary.today_event_counts:
        logged = ", ".join(
            f"{mod}: {count}" for mod, count in ctx.events_summary.today_event_counts.items()
        )
        parts.append(f"Logged today ({ctx.events_summary.total_events_today} events): {logged}")
        if ctx.events_summary.summary:
            parts.append(f"Summary: {ctx.events_summary.summary}")
    else:
        parts.append("Nothing logged today yet.")

    if ctx.recent_workout:
        wo = ctx.recent_workout
        wo_str = f"Recent workout: {wo.training_type or wo.name or 'training'}"
        # Always include when the workout happened — never leave it
        # ambiguous, or the LLM will assume "today."
        if wo.minutes_ago is not None:
            if wo.minutes_ago < 60:
                wo_str += f" ({wo.minutes_ago} min ago)"
            elif wo.minutes_ago < 1440:  # < 24 hours
                hours = wo.minutes_ago / 60
                wo_str += f" ({hours:.0f} hours ago)"
            else:
                days = wo.minutes_ago / 1440
                wo_str += f" ({days:.0f} days ago)"
            # Also include the actual date for clarity
            if wo.event_date:
                wo_str += f" on {wo.event_date.strftime('%b %d')}"
        elif wo.event_date:
            wo_str += f" (on {wo.event_date.strftime('%b %d')})"
        else:
            wo_str += " (date unknown)"
        parts.append(wo_str)

    # On-the-fly insights (e.g., late caffeine, sleep deviation, training gap)
    if ctx.on_the_fly_insights:
        parts.append("--- On-the-fly insights ---")
        for insight in ctx.on_the_fly_insights:
            label = insight.get("type", "insight")
            detail = insight.get("detail") or insight.get("message", "")
            parts.append(f"  {label}: {detail}")

    return "\n".join(parts)
