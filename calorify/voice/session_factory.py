"""
Session Factory — reusable setup for voice sessions and workout engines.

Extracts shared pipeline + session creation logic so both ``ws_server.py``
(production WebSocket) and ``terminal_app.py`` (local testing) can call
the same helpers instead of duplicating ~300 lines of setup.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


@dataclass
class SessionSetupResult:
    """Everything a caller needs after ``build_session()``."""

    session: Any  # VoiceSession
    pipeline: Any  # Pipeline
    conversation_id: str
    conversation_opener: str
    routine: Any  # Optional[Routine]
    routine_id: Optional[str]
    pre_conversation_questions: list[dict]


async def build_session(
    db: Any,
    user_id: str,
    mode: "ConversationMode",  # noqa: F821 — lazy-resolved below
    stt_provider: str = "elevenlabs",
    routine_name: Optional[str] = None,
    workout_mode: str = "ambient",
    on_auto_end: Optional[Callable] = None,
    speaker_gate_enabled: bool = False,
    device_key: Optional[str] = None,
) -> SessionSetupResult:
    """Build a VoiceSession + Pipeline from scratch.

    This is the shared core of ``_handle_new_session`` in ws_server and
    the local terminal app.  WebSocket-specific concerns (sending error
    messages, the ``ws_holder`` dict, etc.) are *not* handled here — the
    caller is responsible for those.

    LLM provider and model are sourced from ``calorify.voice.models``
    (CONVERSATION ModelSpec). Not overridable from the caller — if a
    different model is needed, change models.py.

    Parameters
    ----------
    db:
        MongoDB database handle.
    user_id:
        Authenticated user id.
    mode:
        ``ConversationMode`` enum value.
    stt_provider:
        ``"elevenlabs"`` (default) or ``"cartesia"``.
    routine_name:
        Required when *workout_mode* is ``"assist"``.
    workout_mode:
        ``"ambient"`` (default) or ``"assist"``.
    on_auto_end:
        Optional async callback fired by the inactivity monitor.
    device_key:
        Optional slug of the audio device the session is using (e.g.
        ``"airpods-pro"``, ``"realme-buds-t2"``). Used to load the
        matching ``VoiceFingerprint`` for the speaker-ID gate. Falls
        back to the user's default fingerprint when missing or unknown.

    Returns
    -------
    SessionSetupResult
        Dataclass with session, pipeline, conversation_id, etc.

    Raises
    ------
    ValueError
        If *routine_name* is required but missing, or the named routine
        is not found for the user.
    """
    # Lazy imports to avoid circular-import issues at module level.
    from calorify.app.check_in_context import get_or_compute_context
    from calorify.app.conversation.schema import ConversationMode
    from calorify.app.routine.schema import Routine
    from calorify.app.routine.service import RoutineService
    from calorify.voice.pipeline.core.config import PipelineConfig
    from calorify.voice.pipeline.pipeline import Pipeline
    from calorify.voice.prompt_builder import UserContext
    from calorify.voice.session import VoiceSession

    # ── Pre-conversation context (cached, precomputed on login) ─────────
    user_context = UserContext()
    pre_conversation_questions: list[dict] = []
    conversation_opener: Optional[str] = None
    pre_ctx = None
    try:
        pre_ctx = await get_or_compute_context(
            user_id=user_id, mode=mode.value, db=db,
        )
        user_context = UserContext(
            name=pre_ctx.user.preferred_name,
            timezone="Asia/Kolkata",
            tone_preference=pre_ctx.user.tone_preference,
            topics_to_avoid=pre_ctx.topics_to_avoid,
            module_facts=pre_ctx.module_facts,
        )
        pre_conversation_questions = [
            {
                "intent_id": f"q_{i}",
                "question_text": q.question_text,
                "memory_hint": q.follow_up_on,
                "related_module": q.related_module,
                "priority": q.priority,
            }
            for i, q in enumerate(pre_ctx.questions)
        ]
        conversation_opener = pre_ctx.conversation_opener
    except Exception as exc:
        logger.warning("Pre-conversation failed, using defaults: %s", exc, exc_info=True)

    # ── Routine lookup (assist mode) ────────────────────────────────────
    routine: Optional[Routine] = None
    routine_id: Optional[str] = None
    if mode == ConversationMode.WORKOUT and workout_mode == "assist":
        if not routine_name:
            raise ValueError("routine_name is required for assist mode")

        routine_service = RoutineService(db)
        user_routines = routine_service.list_routines(user_id)
        for r in user_routines:
            if r.name.lower() == routine_name.lower():
                routine = r
                routine_id = r.id
                break

        if routine is None:
            available = [r.name for r in user_routines]
            raise ValueError(
                f"Routine '{routine_name}' not found. Available: {available}"
            )

        logger.info(
            "[session_factory] Routine loaded: %s (%s steps)",
            routine.name, routine.total_steps,
        )

    # ── VoiceSession + conversation document ────────────────────────────
    session = VoiceSession(
        db=db,
        user_id=user_id,
        mode=mode,
        user_context=user_context,
        pre_conversation_questions=pre_conversation_questions,
        user_timezone="Asia/Kolkata",
        routine_id=routine_id,
    )
    pre_ctx_snapshot = pre_ctx.model_dump() if pre_ctx else None
    conversation_id = session.start(pre_conversation_snapshot=pre_ctx_snapshot)
    logger.info("[session_factory] Conversation started: %s", conversation_id)

    # ── Pipeline ────────────────────────────────────────────────────────
    system_prompt = session.build_system_prompt()
    tool_definitions = session.get_tool_definitions()

    pipeline_config = PipelineConfig.from_settings()
    pipeline_config.stt.provider = stt_provider
    # LLM provider + model come from calorify.voice.models.CONVERSATION by
    # default (applied via PipelineConfig/LLMConfig dataclass defaults).
    pipeline_config.system_prompt = system_prompt
    pipeline_config.tool_definitions = tool_definitions
    pipeline_config.conversation_id = conversation_id
    pipeline_config.user_id = user_id

    # Per-session STT keyterm bias (issue #77). Replaces the global default
    # with a tight, context-aware list: floor + routine exercises +
    # user-history exercises. Fewer false positives like "front squat"
    # being mis-recognised when it's not in the user's routine.
    from calorify.voice.pipeline.core.keyterms import compute_keyterms_for_session
    pipeline_config.stt.batch_keyterms = compute_keyterms_for_session(
        user_id=user_id,
        mode_value=mode.value,
        routine=routine,
        db=db,
    )

    # ── Speaker-ID gate (opt-in; loads top-K embeddings from User doc) ──
    if speaker_gate_enabled:
        from calorify.app.user.repository import UserRepository
        from calorify.core.config import settings as _settings

        record = UserRepository(db).get_voice_fingerprint_for_device(
            user_id, device_key,
        )
        if record is not None:
            # Server-side override (env var) wins over the per-user value
            # stored at enrollment. Lets us tune the gate from config
            # without re-enrolling any user.
            override = float(getattr(_settings, "VOICE_SPEAKER_THRESHOLD", 0.0) or 0.0)
            threshold = override if override > 0 else record.threshold
            pipeline_config.speaker_gate.enabled = True
            pipeline_config.speaker_gate.embeddings = list(record.embeddings)
            pipeline_config.speaker_gate.centroid = record.embedding  # legacy mirror
            pipeline_config.speaker_gate.threshold = threshold
            logger.info(
                "[session_factory] Speaker gate enabled for %s "
                "(top-K=%d, threshold=%.2f%s)",
                user_id, len(record.embeddings), threshold,
                f", overridden from {record.threshold:.2f} via VOICE_SPEAKER_THRESHOLD" if override > 0 else "",
            )
        else:
            logger.info(
                "[session_factory] Speaker gate requested but no enrollment "
                "for %s; gate disabled (fail-open)", user_id,
            )
    logger.info(
        "[session_factory] Pipeline: stt=%s, llm=%s/%s",
        stt_provider, pipeline_config.llm.provider, pipeline_config.llm.model,
    )

    # Enable inactivity monitor only in workout mode.
    enable_inactivity = mode == ConversationMode.WORKOUT

    pipeline = Pipeline(
        config=pipeline_config,
        audio_callback=None,
        tool_executor=session.tool_executor,
        question_tracking=session.question_tracking,
        transcript_fn=session.get_transcript,
        enable_inactivity_monitor=enable_inactivity,
        on_auto_end=on_auto_end,
        prompt_rebuild_fn=session.build_system_prompt,
    )

    return SessionSetupResult(
        session=session,
        pipeline=pipeline,
        conversation_id=conversation_id,
        conversation_opener=conversation_opener or "",
        routine=routine,
        routine_id=routine_id,
        pre_conversation_questions=pre_conversation_questions,
    )


async def create_workout_engine(
    pipeline: Any,
    session: Any,
    db: Any,
    user_id: str,
    conversation_id: str,
    routine: Any,
    routine_id: Optional[str],
    on_auto_end: Optional[Callable] = None,
) -> "WorkoutEngine":  # noqa: F821
    """Create and start a :class:`WorkoutEngine`.

    Disables the pipeline's built-in LLM handler and speculation so the
    workout engine takes over response generation. Wires Groq (classifier
    + responder) and OpenAI (state updater) LLM providers.

    Returns the *started* engine instance.
    """
    from calorify.voice.llm import create_llm_provider
    from calorify.voice.models import WORKOUT_CLASSIFIER, WORKOUT_RESPONDER, WORKOUT_STATE
    from calorify.voice.workout.engine import WorkoutEngine
    from calorify.voice.workout.handoff import PreWorkoutHandoff

    pipeline.disable_llm_handler()
    await pipeline.disable_speculation()
    logger.info(
        "[session_factory] LLM handler + speculation disabled — "
        "WorkoutEngine taking over"
    )

    # Classifier and responder both live on Cerebras today (see models.py).
    # Share a client if providers match; otherwise create separate.
    responder_llm = create_llm_provider(WORKOUT_RESPONDER.provider)
    await responder_llm.connect()
    if WORKOUT_CLASSIFIER.provider == WORKOUT_RESPONDER.provider:
        classifier_llm = responder_llm
    else:
        classifier_llm = create_llm_provider(WORKOUT_CLASSIFIER.provider)
        await classifier_llm.connect()
    state_llm_prov = create_llm_provider(WORKOUT_STATE.provider)
    await state_llm_prov.connect()

    handoff = PreWorkoutHandoff(
        routine_id=routine_id,
        summary="Pre-workout conversation completed.",
    )

    engine = WorkoutEngine(
        llm=responder_llm,
        bus=pipeline.bus,
        workout_state=session.workout_state,
        classifier_llm=classifier_llm,
        state_llm_provider=state_llm_prov,
        db=db,
        user_id=user_id,
        conversation_id=conversation_id,
        routine=routine,
        handoff=handoff,
        speak_fn=pipeline.speak,
        on_session_end=on_auto_end,
        classifier_model=WORKOUT_CLASSIFIER.model,
        responder_model=WORKOUT_RESPONDER.model,
        state_model=WORKOUT_STATE.model,
        state_reasoning_effort=WORKOUT_STATE.reasoning_effort,
        classifier_reasoning_effort=WORKOUT_CLASSIFIER.reasoning_effort,
        classifier_strict=WORKOUT_CLASSIFIER.strict,
        responder_reasoning_effort=WORKOUT_RESPONDER.reasoning_effort,
    )
    await engine.start()
    logger.info("[session_factory] WorkoutEngine started")
    return engine
