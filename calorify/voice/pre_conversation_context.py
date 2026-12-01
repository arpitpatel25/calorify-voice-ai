"""
Pre-Conversation Context Builder — Flow 05 implementation.

Runs before every voice conversation begins.  Fetches events, memories,
and active patterns, performs on-the-fly calculations, uses an LLM to
generate personalised questions, and returns a context package for the
voice AI conversation engine.

Spec reference: ``05_FLOW_PRE_CONVERSATION.md``.

Usage::

    from calorify.voice.pre_conversation_context import build_pre_conversation_context

    ctx = build_pre_conversation_context(user_id="abc123", mode="standard")
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.patterns.repository import PatternRepository
from calorify.app.patterns.schema import Pattern
from calorify.app.voice_ai_memory.repository import VoiceAIMemoryRepository
from calorify.app.voice_ai_memory.schema import VoiceAIMemory
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.database import get_db
from calorify.core.enums import ModuleName
from calorify.core.llm import get_llm_provider
from calorify.core.registry import registry
from calorify.voice.question_engine import generate_question_set
from calorify.voice.pre_conversation_schema import (
    ActiveIllnessFact,
    ActiveInjuryFact,
    ActivePatternSummary,
    BriefFacts,
    CyclePhaseFact,
    GeneratedQuestion,
    LastSleepFact,
    LastWorkoutFact,
    OnboardingContext,
    PreConversationContext,
    UserIdentity,
)

logger = logging.getLogger(__name__)

# How many days of recent events to fetch
RECENT_EVENTS_DAYS = 14

# Default questions if LLM call fails
DEFAULT_QUESTIONS = [
    GeneratedQuestion(
        question_text="How are you doing today?",
        priority=1,
        related_module=None,
    ),
    GeneratedQuestion(
        question_text="Any workouts to log?",
        priority=2,
        related_module="training",
    ),
    GeneratedQuestion(
        question_text="How was your sleep?",
        priority=3,
        related_module="sleep",
    ),
]


# ===================================================================
# Main entry point
# ===================================================================


def build_pre_conversation_context(
    user_id: str,
    mode: str = "standard",
    db: Optional[Database] = None,
) -> PreConversationContext:
    """Build the pre-conversation context package for a user.

    Implements the full 6-step flow from ``05_FLOW_PRE_CONVERSATION.md``.

    Parameters
    ----------
    user_id:
        The user's unique identifier.
    mode:
        ``"standard"`` or ``"workout"``.  Passed through to the output package.
    db:
        Optional database handle for testing.  Uses ``get_db()`` if not given.
    """
    if db is None:
        db = get_db()

    # ---------------------------------------------------------------
    # Step 1: Mode Detection
    # ---------------------------------------------------------------
    # Pre-conversation context runs for ALL modes (standard + workout).
    # The mode is passed through to the output so the voice AI knows
    # what to do after the pre-conversation questions are handled.

    # ---------------------------------------------------------------
    # Step 2: Onboarding Check
    # ---------------------------------------------------------------
    memory_repo = VoiceAIMemoryRepository(db)
    core_memory = memory_repo.get_by_user(user_id)

    if core_memory is None:
        # New user — create default VoiceAIMemory, treat as not onboarded
        core_memory = VoiceAIMemory(user_id=user_id)
        memory_repo.create(core_memory)
        logger.info("Created default VoiceAIMemory for new user %s", user_id)

    # Sync timezone from User collection if VoiceAIMemory doesn't have one
    if not core_memory.user_profile.timezone:
        try:
            user_doc = db["User"].find_one(
                {"user_id": user_id},
                {"timezone": 1},
            )
            if user_doc and user_doc.get("timezone"):
                memory_repo.update(user_id, {
                    "user_profile.timezone": user_doc["timezone"],
                })
                core_memory.user_profile.timezone = user_doc["timezone"]
                logger.info("Synced timezone '%s' from User to VoiceAIMemory for %s",
                            user_doc["timezone"], user_id)
        except Exception:
            logger.warning("Failed to sync timezone for %s", user_id, exc_info=True)

    # Check onboarding via OnboardingState (new system)
    from calorify.app.onboarding.repository import OnboardingStateRepository

    onboarding_repo = OnboardingStateRepository(db)
    onboarding_state = onboarding_repo.get_or_create(user_id)

    # Auto-detect: override client mode when onboarding is incomplete.
    # First voice conversation is always onboarding regardless of what
    # the client requested.
    if not onboarding_state.onboarding_mode_completed:
        return _build_onboarding_context(core_memory, onboarding_state, db)

    # ---------------------------------------------------------------
    # Step 3: Fetch Context Data
    # ---------------------------------------------------------------
    recent_events = _fetch_recent_events(db, user_id)
    module_memories, memory_load_failures = _fetch_module_memories(db, user_id)
    active_patterns = _fetch_active_patterns(db, user_id)

    event_counts = {k: len(v) for k, v in recent_events.items()}
    logger.info(
        "[PRE-CONV] Fetched: %d event collections (%s), %d memories, %d active patterns",
        len(recent_events),
        ", ".join(f"{k}:{v}" for k, v in event_counts.items()) or "none",
        len(module_memories),
        len(active_patterns),
    )

    # ---------------------------------------------------------------
    # Coverage tripwire — single line per call that says how healthy
    # this user's memory layer is. A growing "failed" list indicates
    # corruption being written by some upstream path.
    # ---------------------------------------------------------------
    expected_modules = sorted(
        m.name.value for m in registry.get_with_memory()
    )
    loaded_modules = sorted(m.value for m in module_memories.keys())
    missing_modules = sorted(
        set(expected_modules)
        - set(loaded_modules)
        - set(memory_load_failures.keys())
    )
    logger.info(
        "[PRE-CONV-COVERAGE] user=%s expected=%d loaded=%d failed=%d missing=%d "
        "| loaded=%s | failed=%s | missing=%s",
        user_id,
        len(expected_modules),
        len(loaded_modules),
        len(memory_load_failures),
        len(missing_modules),
        ",".join(loaded_modules) or "none",
        ",".join(
            f"{k}({v[:40]})" for k, v in sorted(memory_load_failures.items())
        ) or "none",
        ",".join(missing_modules) or "none",
    )

    # ---------------------------------------------------------------
    # Step 4: On-The-Fly Pattern Calculations
    # ---------------------------------------------------------------
    on_the_fly_insights = _calculate_on_the_fly_insights(
        recent_events=recent_events,
        module_memories=module_memories,
        user_id=user_id,
        db=db,
    )
    if on_the_fly_insights:
        logger.info("[PRE-CONV] On-the-fly insights: %s",
                    ", ".join(i["type"] for i in on_the_fly_insights))

    # ---------------------------------------------------------------
    # Step 5: LLM Question Generation
    # ---------------------------------------------------------------
    questions, opener, tone_guidance, topics_to_avoid, raw_intents = _generate_questions(
        core_memory=core_memory,
        recent_events=recent_events,
        module_memories=module_memories,
        active_patterns=active_patterns,
        on_the_fly_insights=on_the_fly_insights,
        db=db,
        mode=mode,
    )

    # ---------------------------------------------------------------
    # Step 5b: Inject pending onboarding topics as priority questions
    # ---------------------------------------------------------------
    if not onboarding_state.all_complete:
        pending_onboarding = onboarding_state.get_pending_topics()
        if pending_onboarding:
            from calorify.app.onboarding.topics import get_topic_by_id

            onboarding_questions = []
            for topic_entry in pending_onboarding[:3]:  # Max 3 per conversation
                topic_def = get_topic_by_id(topic_entry.topic_id)
                if topic_def:
                    onboarding_questions.append({
                        "question_text": topic_def["capture_instruction"],
                        "priority": 0,  # Highest priority
                        "related_module": None,
                        "related_pattern_id": None,
                        "follow_up_on": f"onboarding:{topic_entry.topic_id}",
                    })

            if onboarding_questions:
                # Prepend onboarding questions before regular questions
                questions = onboarding_questions + (questions or [])
                logger.info(
                    "[PRE-CONV] Injected %d pending onboarding questions",
                    len(onboarding_questions),
                )

    # ---------------------------------------------------------------
    # Step 5c: Build the responder fact pack (Tier 4 of the audit).
    # Curated projection of module memories + recent events for the
    # responder to ground follow-ups in.
    # ---------------------------------------------------------------
    try:
        from calorify.voice.module_fact_pack import build_module_fact_pack
        module_facts = build_module_fact_pack(module_memories, recent_events)
    except Exception:
        logger.warning("Failed to build module fact pack", exc_info=True)
        module_facts = None

    # ---------------------------------------------------------------
    # Step 6: Package and Return
    # ---------------------------------------------------------------
    return _package_context(
        mode=mode,
        core_memory=core_memory,
        questions=questions,
        conversation_opener=opener,
        tone_guidance=tone_guidance,
        topics_to_avoid=topics_to_avoid,
        recent_events=recent_events,
        active_patterns=active_patterns,
        raw_intents=raw_intents,
        module_facts=module_facts,
    )


# ===================================================================
# Step 2: Onboarding context
# ===================================================================


def _build_onboarding_context(
    core_memory: VoiceAIMemory,
    onboarding_state: Any = None,
    db: Any = None,
) -> PreConversationContext:
    """Return an onboarding context built from OnboardingState topics.

    Voice onboarding captures concrete recent data ("walk me through
    your last few days") rather than abstract self-assessments.  The
    extracted answers are written as real events (TrainingEvent,
    SleepEvent, etc.) with ``logged_via=ONBOARDING`` so the recovery
    engine has data to work with from day 1.
    """
    from calorify.app.onboarding.topics import (
        VOICE_ONBOARDING_TOPICS,
        get_topic_by_id,
    )

    # ------------------------------------------------------------------
    # 1. Extract user profile from VoiceAIMemory (synced from UI
    #    onboarding) so the opener can reference what we already know.
    # ------------------------------------------------------------------
    preferred_name = None
    training_style = None
    sessions_per_week = None
    experience_years = None

    if hasattr(core_memory, "user_profile"):
        preferred_name = (
            getattr(core_memory.user_profile, "preferred_name", None)
            or getattr(core_memory.user_profile, "name", None)
        )
        experience_years = getattr(
            core_memory.user_profile, "training_experience_years", None
        )

    if not preferred_name:
        if hasattr(core_memory, "preferences") and hasattr(
            core_memory.preferences, "communication"
        ):
            preferred_name = getattr(
                core_memory.preferences.communication, "preferred_name", None
            )

    if hasattr(core_memory, "preferences") and hasattr(
        core_memory.preferences, "training"
    ):
        training_prefs = core_memory.preferences.training
        training_style = getattr(training_prefs, "training_style", None)
        if not training_style:
            modality = getattr(training_prefs, "training_modality", None)
            if modality:
                training_style = ", ".join(modality)
        sessions_per_week = getattr(training_prefs, "sessions_per_week", None)

    # ------------------------------------------------------------------
    # 2. Build pending voice onboarding topics
    # ------------------------------------------------------------------
    fields_collected: dict[str, bool] = {}
    remaining: list[str] = []
    pending_topic_details: list[dict[str, str]] = []

    if onboarding_state:
        for topic_entry in onboarding_state.topics:
            is_done = topic_entry.status in ("completed", "inferred")
            fields_collected[topic_entry.topic_id] = is_done

            # Only include voice onboarding topics that are still pending
            if (
                not is_done
                and topic_entry.status != "skipped"
                and topic_entry.topic_id in VOICE_ONBOARDING_TOPICS
            ):
                topic_def = get_topic_by_id(topic_entry.topic_id)
                if not topic_def:
                    continue

                # Skip conditions
                skip_reason = topic_def.get("skip_if") or ""
                if skip_reason:
                    # Skip menstrual_confirmation for non-female users
                    if "female" in skip_reason:
                        gender = getattr(core_memory.user_profile, "gender", None)
                        gender_val = gender.value if hasattr(gender, "value") else str(gender or "")
                        tracks_cycle = False
                        if db is not None:
                            user_doc = db["User"].find_one(
                                {"user_id": core_memory.user_id},
                                {"tracks_menstrual_cycle": 1, "gender": 1},
                            )
                            if user_doc:
                                tracks_cycle = user_doc.get("tracks_menstrual_cycle", False)
                                if not gender_val:
                                    gender_val = user_doc.get("gender", "")
                        if "female" not in gender_val.lower() or not tracks_cycle:
                            continue

                remaining.append(topic_def["capture_instruction"])
                pending_topic_details.append({
                    "topic_id": topic_def["topic_id"],
                    "display_name": topic_def["display_name"],
                    "instruction": topic_def["capture_instruction"],
                })

    # ------------------------------------------------------------------
    # 3. Build personalised conversation opener
    # ------------------------------------------------------------------
    name_part = preferred_name or "there"

    # Build a context-aware opener that references UI onboarding answers
    profile_parts: list[str] = []
    if training_style:
        profile_parts.append(training_style.lower())
    if experience_years:
        profile_parts.append(f"for {experience_years}")
    if sessions_per_week:
        profile_parts.append(f"about {sessions_per_week} days a week")

    if profile_parts:
        profile_summary = ", ".join(profile_parts)
        opener = (
            f"Hey {name_part}! So you've been doing {profile_summary}. "
            "Before we get going, I'd love to get caught up on your "
            "last few days — walk me through what you've been up to."
        )
    else:
        opener = (
            f"Hey {name_part}! Before we get going, I'd love to get "
            "caught up on your last few days — what have you been up to?"
        )

    # ------------------------------------------------------------------
    # 4. Build GeneratedQuestion objects for the question tracker (Layer 6)
    # ------------------------------------------------------------------
    # Compound topics (recent_training, recent_sleep) are expanded into
    # day-specific questions so the tracker marks each day individually
    # rather than marking the whole topic covered after one answer.
    from calorify.voice.pre_conversation_schema import GeneratedQuestion

    onboarding_questions: list[GeneratedQuestion] = []
    priority_counter = 0
    pending_topic_ids = {d["topic_id"] for d in pending_topic_details}

    # --- Training: 3 specific day questions ---
    if "recent_training" in pending_topic_ids:
        for day_q in [
            "What did you train yesterday? What type of workout, how hard was it, and roughly how long?",
            "What about the day before yesterday — did you train? If so, what did you do and how intense was it?",
            "Any other training earlier this week? Even a light session or cardio counts.",
        ]:
            onboarding_questions.append(GeneratedQuestion(
                question_text=day_q,
                priority=priority_counter,
                related_module="onboarding",
                follow_up_on="onboarding:recent_training",
            ))
            priority_counter += 1

    # --- Sleep: 2 specific night questions ---
    if "recent_sleep" in pending_topic_ids:
        for night_q in [
            "How did you sleep last night? Roughly how many hours, and did you sleep well or poorly?",
            "What about the night before — was that a better or worse night?",
        ]:
            onboarding_questions.append(GeneratedQuestion(
                question_text=night_q,
                priority=priority_counter,
                related_module="onboarding",
                follow_up_on="onboarding:recent_sleep",
            ))
            priority_counter += 1

    # --- Single-answer topics: one question each ---
    single_answer_topics = {
        "current_soreness", "current_injuries", "current_wellness",
        "recent_alcohol", "menstrual_confirmation", "upcoming_events",
    }
    for detail in pending_topic_details:
        if detail["topic_id"] in single_answer_topics:
            onboarding_questions.append(GeneratedQuestion(
                question_text=detail["instruction"],
                priority=priority_counter,
                related_module="onboarding",
                follow_up_on=f"onboarding:{detail['topic_id']}",
            ))
            priority_counter += 1

    # ------------------------------------------------------------------
    # 5. Build conversation instructions for the onboarding context
    # ------------------------------------------------------------------
    instructions = (
        "This is a new user's first voice conversation. You already "
        "know their basic profile from signup. Your job is to capture "
        "their recent training, sleep, and body state so the recovery "
        "engine can start working from day one.\n\n"
        "TOPICS TO COVER (in order of priority):\n"
    )
    for detail in pending_topic_details:
        instructions += f"- {detail['display_name']}: {detail['instruction']}\n"

    logger.info(
        "[PRE-CONV] Onboarding context: name=%s, training=%s, "
        "freq=%s, exp=%s, pending=%d topics → %d questions "
        "(expanded from compound topics)",
        preferred_name, training_style, sessions_per_week,
        experience_years, len(pending_topic_details),
        len(onboarding_questions),
    )

    return PreConversationContext(
        mode="onboarding",
        user=UserIdentity(
            user_id=core_memory.user_id,
            preferred_name=preferred_name,
        ),
        questions=onboarding_questions,
        conversation_opener=opener,
        onboarding=OnboardingContext(
            user_name=preferred_name,
            onboarding_fields_collected=fields_collected,
            remaining_questions=remaining,
            conversation_instructions=instructions,
        ),
    )


# ===================================================================
# Step 3: Fetch context data
# ===================================================================


def _fetch_recent_events(
    db: Database,
    user_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch the last ``RECENT_EVENTS_DAYS`` (currently 14) days of events
    from all module event collections.

    The ``N days`` window is anchored on the user's *local* today, not
    UTC. Otherwise an IST user calling just after midnight local would
    see a window that ends 5.5h before their actual "now" and can
    silently drop the last few events they logged.

    Returns a dict mapping collection name → list of raw event dicts.
    Uses the existing module registry to discover event repos.
    Gracefully skips any collection that fails.
    """
    from calorify.core.utils import user_local_day_bounds

    today_start, _ = user_local_day_bounds(user_id, db)
    cutoff = today_start - timedelta(days=RECENT_EVENTS_DAYS)
    all_events: dict[str, list[dict[str, Any]]] = {}

    for module in registry.get_all():
        # Primary event repo
        try:
            repo = module.create_repository(db)
            collection_name = repo.collection_name
            cursor = db[collection_name].find({
                "user_id": user_id,
                "event_date": {"$gte": cutoff},
                "deleted": False,
            }).sort("event_date", -1).limit(100)
            docs = [_serialise_doc(doc) for doc in cursor]
            if docs:
                all_events[collection_name] = docs
        except Exception:
            logger.warning(
                "Failed to fetch events from %s for user %s",
                module.name.value,
                user_id,
                exc_info=True,
            )

        # Recovery has a secondary event repo (RecoveryAction)
        if hasattr(module, "create_action_repository"):
            try:
                action_repo = module.create_action_repository(db)
                collection_name = action_repo.collection_name
                cursor = db[collection_name].find({
                    "user_id": user_id,
                    "event_date": {"$gte": cutoff},
                    "deleted": False,
                }).sort("event_date", -1).limit(100)
                docs = [_serialise_doc(doc) for doc in cursor]
                if docs:
                    all_events[collection_name] = docs
            except Exception:
                logger.warning(
                    "Failed to fetch action events from %s for user %s",
                    module.name.value,
                    user_id,
                    exc_info=True,
                )

    return all_events


def _fetch_module_memories(
    db: Database,
    user_id: str,
) -> tuple[dict[ModuleName, BaseModuleMemory], dict[str, str]]:
    """Fetch all module memories for a user.

    Returns ``(memories, load_failures)``:

    * ``memories``: dict mapping ModuleName → memory model instance for
      every module that loaded successfully.
    * ``load_failures``: dict mapping module-name-string → short error
      message for every module that had a document but failed to parse.
      Modules with no document at all are NOT in load_failures (that's a
      legitimate "user hasn't used this module" state, not a corruption).

    ``BaseModuleMemory.from_mongo`` runs in partial-recovery mode, so a
    memory only ends up in ``load_failures`` if even the minimal-defaults
    fallback couldn't be constructed.
    """
    memories: dict[ModuleName, BaseModuleMemory] = {}
    load_failures: dict[str, str] = {}

    for module in registry.get_with_memory():
        module_key = module.name.value
        try:
            collection_name = _get_memory_collection_name(module_key)
            doc = db[collection_name].find_one({"user_id": user_id})
            if doc is None:
                continue
            memory_cls = module.memory_schema
            memories[module.name] = memory_cls.from_mongo(doc)
        except Exception as exc:
            load_failures[module_key] = f"{type(exc).__name__}: {str(exc)[:200]}"
            logger.warning(
                "Failed to fetch %s memory for user %s",
                module_key,
                user_id,
                exc_info=True,
            )

    return memories, load_failures


def _fetch_active_patterns(
    db: Database,
    user_id: str,
) -> list[Pattern]:
    """Fetch active patterns for a user. Returns empty list on failure.

    When ``settings.PATTERNS_ENABLED`` is False, short-circuits and
    returns ``[]`` so no pattern text is built into the question-engine
    LLM prompts — saves tokens on every voice call.
    """
    from calorify.core.config import settings as _settings

    if not _settings.PATTERNS_ENABLED:
        return []

    try:
        repo = PatternRepository(db)
        return repo.get_active_by_user(user_id)
    except Exception:
        logger.warning(
            "Failed to fetch active patterns for user %s",
            user_id,
            exc_info=True,
        )
        return []


# ===================================================================
# Step 4: On-the-fly pattern calculations
# ===================================================================


def _calculate_on_the_fly_insights(
    *,
    recent_events: dict[str, list[dict[str, Any]]],
    module_memories: dict[ModuleName, BaseModuleMemory],
    user_id: str,
    db: Database,
) -> list[dict[str, str]]:
    """Run lightweight real-time checks on fetched data.

    These are NOT the same as Pattern collection patterns — they are simple,
    code-based checks that detect notable conditions right now.

    ``user_id`` and ``db`` are required so "today" / "yesterday" decisions
    can be resolved in the user's local timezone (User.timezone) rather
    than UTC — otherwise insights like "late caffeine" would silently drop
    events logged after midnight local for IST users.
    """
    insights: list[dict[str, str]] = []

    # 1. Late caffeine check
    _check_late_caffeine(insights, recent_events, module_memories, user_id, db)

    # 2. Late meal check
    _check_late_meal(insights, recent_events, module_memories, user_id, db)

    # 3. Training gap check
    _check_training_gap(insights, recent_events)

    # 4. Sleep deviation check
    _check_sleep_deviation(insights, recent_events, module_memories)

    # 5. Active illness check
    _check_active_illness(insights, recent_events)

    # 6. Active injury check
    _check_active_injury(insights, recent_events)

    # 7. Menstrual cycle phase
    _check_cycle_phase(insights, module_memories)

    return insights


def _check_late_caffeine(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
    memories: dict[ModuleName, BaseModuleMemory],
    user_id: str,
    db: Database,
) -> None:
    """Check for caffeine consumed after the user's cutoff time.

    "Today" is resolved in the user's local timezone — a caffeine event
    logged at 01:00 IST still belongs to April 11 from the user's POV,
    but in UTC it's April 10 20:30. Using UTC here would silently drop
    the insight for every IST user logging late at night.
    """
    caffeine_mem = memories.get(ModuleName.CAFFEINE)
    if caffeine_mem is None:
        return

    baselines = caffeine_mem.baselines
    threshold = None
    if isinstance(baselines, dict):
        threshold = baselines.get("late_caffeine_threshold")
    elif hasattr(baselines, "late_caffeine_threshold"):
        threshold = baselines.late_caffeine_threshold

    if not threshold:
        return

    from calorify.core.utils import user_local_day_bounds

    caffeine_events = events.get("CaffeineEvent", [])
    today_start, today_end = user_local_day_bounds(user_id, db)
    for evt in caffeine_events:
        evt_date = evt.get("event_date")
        if evt_date is None:
            continue
        if evt_date.tzinfo is None:
            evt_date = evt_date.replace(tzinfo=timezone.utc)
        if today_start <= evt_date < today_end:
            time_consumed = evt.get("time_consumed") or evt.get("caffeine_time")
            if time_consumed and _time_is_after(time_consumed, threshold):
                insights.append({
                    "type": "late_caffeine",
                    "detail": f"User had caffeine at {time_consumed}, after their usual cutoff of {threshold}",
                })
                return


def _check_late_meal(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
    memories: dict[ModuleName, BaseModuleMemory],
    user_id: str,
    db: Database,
) -> None:
    """Check for dinner eaten after the user's threshold.

    "Today" is the user's local calendar day — see the docstring on
    ``_check_late_caffeine`` for the timezone rationale.
    """
    nutrition_mem = memories.get(ModuleName.NUTRITION)
    if nutrition_mem is None:
        return

    baselines = nutrition_mem.baselines
    threshold = None
    if isinstance(baselines, dict):
        meal_timing = baselines.get("meal_timing", {})
        threshold = meal_timing.get("late_dinner_threshold") if isinstance(meal_timing, dict) else None
    elif hasattr(baselines, "meal_timing"):
        threshold = getattr(baselines.meal_timing, "late_dinner_threshold", None)

    if not threshold:
        return

    from calorify.core.utils import user_local_day_bounds

    calorie_events = events.get("CalorieEvent", [])
    today_start, today_end = user_local_day_bounds(user_id, db)
    for evt in calorie_events:
        evt_date = evt.get("event_date")
        if evt_date is None:
            continue
        if evt_date.tzinfo is None:
            evt_date = evt_date.replace(tzinfo=timezone.utc)
        if today_start <= evt_date < today_end:
            if evt.get("meal_type") == "dinner":
                meal_time = evt.get("meal_time")
                if meal_time and _time_is_after(meal_time, threshold):
                    insights.append({
                        "type": "late_dinner",
                        "detail": f"User had dinner at {meal_time}, after their usual threshold of {threshold}",
                    })
                    return


def _check_training_gap(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
) -> None:
    """Check if there's been no training in the last 3 days."""
    training_events = events.get("TrainingEvent", [])
    if not training_events:
        insights.append({
            "type": "training_gap",
            "detail": "No training logged in the last 3 days",
        })


def _check_sleep_deviation(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
    memories: dict[ModuleName, BaseModuleMemory],
) -> None:
    """Check if last sleep deviates significantly from baseline."""
    sleep_mem = memories.get(ModuleName.SLEEP)
    if sleep_mem is None:
        return

    baselines = sleep_mem.baselines
    usual_duration = None
    if isinstance(baselines, dict):
        usual_duration = baselines.get("duration_usual")
    elif hasattr(baselines, "duration_usual"):
        usual_duration = baselines.duration_usual

    if not usual_duration:
        return

    sleep_events = events.get("SleepEvent", [])
    if not sleep_events:
        return

    last_sleep = sleep_events[0]
    total_hours = last_sleep.get("total_hours")
    if total_hours is not None and abs(total_hours - usual_duration) > 1.5:
        insights.append({
            "type": "sleep_deviation",
            "detail": f"Last sleep was {total_hours}h vs usual {usual_duration}h",
        })


def _check_active_illness(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
) -> None:
    """Check for any active illness."""
    illness_events = events.get("IllnessEvent", [])
    for evt in illness_events:
        status = evt.get("status")
        if status in ("onset", "active", "worsening"):
            insights.append({
                "type": "active_illness",
                "detail": f"User has active illness: {evt.get('illness_type', 'unknown')} ({evt.get('severity', 'unknown')})",
            })
            return


def _check_active_injury(
    insights: list[dict[str, str]],
    events: dict[str, list[dict[str, Any]]],
) -> None:
    """Check for any active injury."""
    injury_events = events.get("InjuryEvent", [])
    for evt in injury_events:
        status = evt.get("status")
        if status in ("active", "new"):
            insights.append({
                "type": "active_injury",
                "detail": f"User has active injury: {evt.get('body_part', 'unknown')} ({evt.get('pain_level', '?')}/10)",
            })
            return


def _check_cycle_phase(
    insights: list[dict[str, str]],
    memories: dict[ModuleName, BaseModuleMemory],
) -> None:
    """Check current menstrual cycle phase if applicable."""
    menstrual_mem = memories.get(ModuleName.MENSTRUAL_CYCLE)
    if menstrual_mem is None:
        return

    # MenstrualCycleMemory has a current_cycle field
    current_cycle = None
    if hasattr(menstrual_mem, "current_cycle"):
        current_cycle = menstrual_mem.current_cycle
    elif isinstance(menstrual_mem.baselines, dict):
        return  # No current_cycle info in baselines-only memory

    if current_cycle and hasattr(current_cycle, "current_phase"):
        phase = current_cycle.current_phase
        day = getattr(current_cycle, "current_day", "?")
        if phase:
            insights.append({
                "type": "cycle_phase",
                "detail": f"Currently in {phase} phase, day {day}",
            })


# ===================================================================
# Step 5: LLM Question Generation
# ===================================================================


def _generate_questions(
    *,
    core_memory: VoiceAIMemory,
    recent_events: dict[str, list[dict[str, Any]]],
    module_memories: dict[ModuleName, BaseModuleMemory],
    active_patterns: list[Pattern],
    on_the_fly_insights: list[dict[str, str]],
    db: Optional[Database] = None,
    mode: str = "standard",
) -> tuple[list[GeneratedQuestion], Optional[str], Optional[str], list[str], list[Any]]:
    """Generate personalised questions via the multi-phase question engine.

    Returns (questions, opener, tone_guidance, topics_to_avoid, raw_intents).
    Falls back to defaults if the engine fails entirely.
    """
    try:
        result = generate_question_set(
            voice_ai_memory=core_memory,
            recent_events=recent_events,
            module_memories=module_memories,
            active_patterns=active_patterns,
            call_metadata={
                "db": db,
                "user_id": core_memory.user_id,
                "mode": mode,
                "on_the_fly_insights": on_the_fly_insights,
            },
        )

        questions = [
            GeneratedQuestion(
                question_text=q.question_text,
                priority=q.priority,
                related_module=q.related_module,
                related_pattern_id=q.related_pattern_id,
                follow_up_on=q.follow_up_on,
            )
            for q in result.questions
        ]

        return (
            questions or DEFAULT_QUESTIONS,
            result.conversation_opener or None,
            result.tone_guidance or None,
            result.topics_to_avoid,
            result.raw_intents,
        )

    except Exception:
        logger.warning(
            "Question engine failed, using defaults",
            exc_info=True,
        )
        return (DEFAULT_QUESTIONS, None, None, [], [])


# ===================================================================
# Step 6: Package context
# ===================================================================


def _package_context(
    *,
    mode: str,
    core_memory: VoiceAIMemory,
    questions: list[GeneratedQuestion],
    conversation_opener: Optional[str],
    tone_guidance: Optional[str],
    topics_to_avoid: list[str],
    recent_events: dict[str, list[dict[str, Any]]],
    active_patterns: list[Pattern],
    raw_intents: Optional[list[Any]] = None,
    module_facts: Optional[Any] = None,
) -> PreConversationContext:
    """Assemble the final context package."""

    prefs = core_memory.preferences.communication

    user = UserIdentity(
        user_id=core_memory.user_id,
        preferred_name=prefs.preferred_name,
        primary_goal=(
            core_memory.goals.primary_goal.value
            if core_memory.goals.primary_goal
            else None
        ),
        current_focus=core_memory.goals.current_focus,
        tone_preference=(
            prefs.tone_preference.value if prefs.tone_preference else None
        ),
        detail_level=(
            prefs.detail_level.value if prefs.detail_level else None
        ),
        asks_follow_up_questions=prefs.asks_follow_up_questions or True,
    )

    brief_facts = _build_brief_facts(recent_events, core_memory)
    pattern_summaries = _build_pattern_summaries(active_patterns)

    return PreConversationContext(
        mode=mode,
        user=user,
        questions=questions,
        raw_intents=raw_intents or [],
        conversation_opener=conversation_opener,
        tone_guidance=tone_guidance,
        topics_to_avoid=topics_to_avoid,
        brief_facts=brief_facts,
        active_pattern_summaries=pattern_summaries,
        module_facts=module_facts,
    )


# ===================================================================
# Formatting helpers (data → prompt strings)
# ===================================================================


def _format_recent_events_for_prompt(
    events: dict[str, list[dict[str, Any]]],
) -> str:
    """Format recent events into a readable string for the LLM prompt."""
    if not events:
        return "No recent events found."

    parts = []
    for collection, event_list in events.items():
        module_label = collection.replace("Event", "").replace("Checkin", " Check-in")
        parts.append(f"\n--- {module_label} ({len(event_list)} events) ---")
        for evt in event_list[:10]:  # Cap at 10 per module for token efficiency
            date = evt.get("event_date", "unknown date")
            if hasattr(date, "strftime"):
                date = date.strftime("%Y-%m-%d %H:%M")
            # Build a compact summary based on available fields
            summary_parts = [f"Date: {date}"]
            for key in ("meal_type", "training_type", "total_hours", "quality",
                        "energy_level", "mood", "severity", "pain_level",
                        "total_calories", "total_protein_g"):
                val = evt.get(key)
                if val is not None:
                    label = key.replace("_", " ").title()
                    summary_parts.append(f"{label}: {val}")
            notes = evt.get("notes")
            if notes:
                summary_parts.append(f"Notes: {notes}")
            parts.append("  " + " | ".join(summary_parts))

    return "\n".join(parts)


def _format_memory_notes_for_prompt(
    memories: dict[ModuleName, BaseModuleMemory],
) -> str:
    """Format module memory notes into a string for the LLM prompt."""
    if not memories:
        return "No memory notes available."

    parts = []
    for module, mem in memories.items():
        notes = mem.memory_notes
        if notes and notes.strip():
            parts.append(f"[{module.value}]: {notes.strip()}")

    return "\n".join(parts) if parts else "No memory notes available."


def _format_active_patterns_for_prompt(patterns: list[Pattern]) -> str:
    """Format active patterns into a string for the LLM prompt."""
    if not patterns:
        return "No active patterns."

    parts = []
    for p in patterns:
        guidance = (
            p.warning_text or p.suggestion_text
            or p.encouragement_text or p.insight_text or ""
        )
        parts.append(
            f"- [{p.pattern_type.value}] {p.pattern_name}: "
            f"{p.pattern_description} "
            f"(confidence: {p.confidence.value}, guidance: {guidance})"
        )

    return "\n".join(parts)


def _format_insights_for_prompt(insights: list[dict[str, str]]) -> str:
    """Format on-the-fly insights into a string for the LLM prompt."""
    if not insights:
        return "No notable insights detected."

    return "\n".join(f"- [{i['type']}] {i['detail']}" for i in insights)


def _format_recent_mentions_for_prompt(core_memory: VoiceAIMemory) -> str:
    """Format recent mentions into a string for the LLM prompt."""
    active_mentions = [
        m for m in core_memory.recent_mentions
        if (m.status.value if hasattr(m.status, "value") else m.status) == "active"
    ]
    if not active_mentions:
        return "No recent mentions."

    return "\n".join(
        f"- {m.mention} (category: {m.category.value if m.category else 'other'})"
        for m in active_mentions
    )


# ===================================================================
# Brief facts helpers
# ===================================================================


def _build_brief_facts(
    events: dict[str, list[dict[str, Any]]],
    core_memory: VoiceAIMemory,
) -> BriefFacts:
    """Build summarised brief facts from recent events.

    Matches the ``brief_facts`` structure in ``05_FLOW_PRE_CONVERSATION.md`` Step 6.
    """
    last_workout = None
    last_sleep = None
    active_illness = None
    active_injury = None
    cycle_phase = None

    # Last workout
    training = events.get("TrainingEvent", [])
    if training:
        last = training[0]
        date = last.get("event_date", "")
        if hasattr(date, "strftime"):
            date = date.strftime("%Y-%m-%d")
        last_workout = LastWorkoutFact(
            type=last.get("training_type"),
            date=str(date),
            notable=last.get("notes"),
        )

    # Last sleep
    sleep = events.get("SleepEvent", [])
    if sleep:
        last = sleep[0]
        date = last.get("event_date", "")
        if hasattr(date, "strftime"):
            date = date.strftime("%Y-%m-%d")
        last_sleep = LastSleepFact(
            hours=last.get("total_hours"),
            quality=last.get("quality"),
            date=str(date),
        )

    # Active illness
    illness = events.get("IllnessEvent", [])
    for evt in illness:
        if evt.get("status") in ("onset", "active", "worsening"):
            active_illness = ActiveIllnessFact(
                type=evt.get("illness_type"),
                severity=evt.get("severity"),
                day_number=evt.get("day_number"),
            )
            break

    # Active injury
    injury = events.get("InjuryEvent", [])
    for evt in injury:
        if evt.get("status") in ("active", "new"):
            active_injury = ActiveInjuryFact(
                body_part=evt.get("body_part"),
                pain_level=evt.get("pain_level"),
                status=evt.get("status"),
            )
            break

    # Recent mentions summary
    recent_mentions_summary = [
        m.mention
        for m in core_memory.recent_mentions
        if (m.status.value if hasattr(m.status, "value") else m.status) == "active"
    ]

    return BriefFacts(
        last_workout=last_workout,
        last_sleep=last_sleep,
        active_illness=active_illness,
        active_injury=active_injury,
        cycle_phase=cycle_phase,
        recent_mentions_summary=recent_mentions_summary,
    )


def _build_pattern_summaries(
    patterns: list[Pattern],
) -> list[ActivePatternSummary]:
    """Build summarised pattern info for the conversation AI."""
    summaries = []
    for p in patterns:
        guidance = (
            p.warning_text or p.suggestion_text
            or p.encouragement_text or p.insight_text
        )
        summaries.append(ActivePatternSummary(
            pattern_id=p.pattern_id,
            pattern_name=p.pattern_name,
            what_to_watch_for=p.pattern_description,
            guidance_to_surface=guidance,
            guidance_type=p.intervention_type.value,
        ))
    return summaries


# ===================================================================
# Utility helpers
# ===================================================================


def _time_is_after(time_str: str, threshold_str: str) -> bool:
    """Compare two time strings (e.g., "10:30pm" vs "9:00pm").

    Supports formats: "HH:MM", "H:MMam/pm", "HH:MMam/pm", "HH:MM:SS".
    Returns True if *time_str* is after *threshold_str*.
    """
    def _parse(s: str) -> int:
        """Convert a time string to minutes since midnight."""
        s = s.strip().lower()
        is_pm = "pm" in s
        is_am = "am" in s
        s = s.replace("am", "").replace("pm", "").strip()

        parts = s.split(":")
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0

        if is_pm and hour != 12:
            hour += 12
        elif is_am and hour == 12:
            hour = 0

        return hour * 60 + minute

    try:
        return _parse(time_str) > _parse(threshold_str)
    except (ValueError, IndexError):
        return False


def _get_memory_collection_name(module_name: str) -> str:
    """Derive the memory collection name from a module name.

    Convention: PascalCase + 'Memory', e.g. 'nutrition' → 'NutritionMemory'.
    Same logic as ``pattern_worker._get_memory_collection_name``.
    """
    parts = module_name.split("_")
    pascal = "".join(part.capitalize() for part in parts)
    return f"{pascal}Memory"


def _serialise_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw MongoDB document to a JSON-safe dict.

    Handles ObjectId and datetime conversion.
    Same logic as ``pattern_worker._serialise_doc``.
    """
    from bson import ObjectId

    result = {}
    for key, value in doc.items():
        if isinstance(value, ObjectId):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key] = value
        elif isinstance(value, dict):
            result[key] = _serialise_doc(value)
        elif isinstance(value, list):
            result[key] = [
                _serialise_doc(item) if isinstance(item, dict)
                else str(item) if isinstance(item, ObjectId)
                else item
                for item in value
            ]
        else:
            result[key] = value
    return result
