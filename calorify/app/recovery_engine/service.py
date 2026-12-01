"""
Recovery Engine Service — Morning trigger that produces the daily
recovery assessment after sleep is logged.

Takes the pre-computed context from the nightly job, adds today's
fresh data (sleep, energy, soreness, mood), makes one LLM call
following the runbook protocol, and stores the RecoveryAssessment.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from calorify.app.recovery_engine.repository import (
    RecoveryAssessmentRepository,
    RecoveryEngineBaselineRepository,
)
from calorify.app.recovery_engine.schema import (
    BankStateAssessment,
    ReadinessRecommendation,
    RecoveryAssessment,
    SubAccountBalance,
)
from calorify.core.llm import get_llm_provider
from calorify.core.utils import user_local_day_bounds
from calorify.workers.prompts.nightly.recovery_assessment import (
    RecoveryAssessmentResponse,
    build_morning_assessment_prompt,
)

logger = logging.getLogger(__name__)


def run_morning_assessment(
    user_id: str,
    db: Any,
    now: Optional[datetime] = None,
) -> Optional[RecoveryAssessment]:
    """Produce today's recovery assessment after sleep is logged.

    This is the morning trigger. It:
    1. Checks prerequisites (baseline exists, onboarding complete, not already assessed today)
    2. Loads pre-computed context from nightly job
    3. Fetches today's fresh data (sleep, energy, soreness, mood)
    4. Makes one LLM call with the full context + runbook protocol
    5. Validates and stores the RecoveryAssessment

    Args:
        user_id: The user to assess.
        db: MongoDB database connection.
        now: Override current time (for testing with fixed timestamps).

    Returns the assessment if produced, None if skipped.
    """
    started_at = time.time()
    if now is None:
        now = datetime.now(timezone.utc)

    baseline_repo = RecoveryEngineBaselineRepository(db)
    assessment_repo = RecoveryAssessmentRepository(db)

    # ----- Step 1: Check prerequisites -----
    baseline = baseline_repo.get_by_user(user_id)
    if baseline is None:
        logger.info(
            "[RECOVERY-MORNING] No baseline for user %s, skipping", user_id,
        )
        return None

    if not baseline.onboarding_complete:
        logger.info(
            "[RECOVERY-MORNING] Onboarding incomplete for user %s, skipping",
            user_id,
        )
        return None

    # Compute user-local "today" bounds once — reused for the dedup check
    # and the fresh-data queries below.
    today_start, today_end = user_local_day_bounds(user_id, db, now)

    if assessment_repo.exists_for_day(user_id, today_start, today_end):
        logger.info(
            "[RECOVERY-MORNING] Assessment already exists for user %s today, skipping",
            user_id,
        )
        return None

    if baseline.pre_computed is None:
        logger.info(
            "[RECOVERY-MORNING] No pre-computed context for user %s "
            "(nightly job hasn't run yet), skipping",
            user_id,
        )
        return None

    # ----- Step 2: Load pre-computed context -----
    pre_computed = baseline.pre_computed
    fingerprint = baseline.fingerprint

    logger.info(
        "[RECOVERY-MORNING] Running assessment for user %s", user_id,
    )

    # ----- Step 3: Fetch today's fresh data -----
    # Reuse the user-local day bounds computed above. "Today" must be the
    # user's local calendar day, NOT UTC — for an IST user logging sleep
    # at 02:00 local (20:30 UTC prior day), UTC midnight would drop the
    # entire event from these queries.

    # Today's sleep (the trigger)
    sleep_event = db["SleepEvent"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": today_start, "$lt": today_end},
        },
        sort=[("event_date", -1)],
    )

    today_sleep = {}
    if sleep_event:
        today_sleep = {
            "duration": sleep_event.get("duration_hours", "N/A"),
            "quality": sleep_event.get("sleep_quality", "N/A"),
            "freshness": sleep_event.get("restfulness", "N/A"),
            "time_to_fall_asleep": sleep_event.get(
                "time_to_fall_asleep_minutes", "not reported",
            ),
            "night_waking": "yes" if sleep_event.get("disruptions") else "not reported",
        }

    # Today's energy
    energy_event = db["EnergyEvent"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": today_start, "$lt": today_end},
        },
        sort=[("event_date", -1)],
    )
    today_energy = "not reported"
    if energy_event:
        today_energy = f"{energy_event.get('energy_level', '?')}/10"

    # Today's recovery check-in
    recovery_checkin = db["RecoveryCheckin"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": today_start, "$lt": today_end},
        },
        sort=[("event_date", -1)],
    )
    today_soreness = "none reported"
    if recovery_checkin:
        areas = recovery_checkin.get("soreness_areas", [])
        if areas:
            area_strs = [
                f"{a.get('body_part', '?')}: {a.get('severity', '?')}/10"
                for a in areas
            ]
            today_soreness = ", ".join(area_strs)
            overall = recovery_checkin.get("overall_soreness")
            if overall:
                today_soreness = f"Overall {overall}/10. Areas: {today_soreness}"
        else:
            overall = recovery_checkin.get("overall_soreness")
            if overall:
                today_soreness = f"Overall {overall}/10"

    # Today's mood/motivation
    mental_event = db["MentalStateEvent"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": today_start, "$lt": today_end},
        },
        sort=[("event_date", -1)],
    )
    today_mood = "not reported"
    if mental_event:
        parts = []
        if mental_event.get("mood"):
            parts.append(f"mood {mental_event['mood']}/10")
        if mental_event.get("motivation_level"):
            parts.append(f"motivation {mental_event['motivation_level']}/10")
        if mental_event.get("stress_level"):
            parts.append(f"stress {mental_event['stress_level']}/10")
        today_mood = ", ".join(parts) if parts else "not reported"

    # User's self-report from today's conversation
    today_conv = db["Conversation"].find_one(
        {
            "user_id": user_id,
            "started_at": {"$gte": today_start, "$lt": today_end},
        },
        {"conversation_summary": 1},
        sort=[("started_at", -1)],
    )
    self_report = ""
    if today_conv and today_conv.get("conversation_summary"):
        self_report = today_conv["conversation_summary"][:200]

    today_data = {
        "sleep": today_sleep,
        "energy": today_energy,
        "soreness": today_soreness,
        "mood_motivation": today_mood,
        "self_report": self_report,
    }

    # ----- Step 4: Fetch active patterns -----
    # When the patterns subsystem is disabled via settings.PATTERNS_ENABLED,
    # force the patterns text to a fixed "(disabled)" stub so no pattern
    # content pads the morning assessment prompt (saves tokens) and so
    # downstream code can't silently use stale pre-computed pattern text.
    from calorify.core.config import settings as _settings

    if not _settings.PATTERNS_ENABLED:
        patterns_formatted = "(patterns disabled)"
    else:
        patterns_formatted = (
            pre_computed.active_patterns_formatted or "(no active patterns)"
        )

    # ----- Step 5: Build deposit quality for last 3 nights -----
    deposit_nights = _build_deposit_nights(db, user_id, now)

    # ----- Step 6: Build systemic signals -----
    bank_ind = pre_computed.bank_indicators
    systemic_signals = {
        "rpe_trend": bank_ind.rpe_trend or "N/A",
        "consecutive_hard_days": bank_ind.consecutive_hard_days or 0,
        "motivation_trend": bank_ind.motivation_trend or "N/A",
        "deposit_quality_trend": bank_ind.deposit_quality_trend or "N/A",
    }

    # ----- Step 7: Build pre-check results -----
    pre_check_results = {
        "injury_flags": ", ".join(pre_computed.active_injury_flags)
        if pre_computed.active_injury_flags
        else "None",
        "illness_flag": "Active" if pre_computed.active_illness else "None",
        "break_info": pre_computed.detraining_adjustment
        if pre_computed.break_detected
        else "None",
        "menstrual_phase": (
            f"{pre_computed.menstrual_phase} ({pre_computed.menstrual_phase_modifier})"
            if pre_computed.menstrual_phase
            else "Not tracked"
        ),
        "acute_chronic_ratio": (
            f"{pre_computed.acute_chronic_ratio:.2f}"
            if pre_computed.acute_chronic_ratio is not None
            else "N/A"
        ),
        "acute_chronic_warning": (
            "⚠️ Above 1.3 — injury risk elevated"
            if pre_computed.acute_chronic_ratio and pre_computed.acute_chronic_ratio > 1.3
            else ""
        ),
        "data_completeness": (
            f"{pre_computed.data_completeness_score * 100:.0f}"
            if pre_computed.data_completeness_score is not None
            else "N/A"
        ),
        "scenarios": _determine_scenarios(baseline, pre_computed, now),
    }

    # ----- Step 8: Get yesterday's assessment for trend -----
    # Yesterday's local day = today's local bounds shifted back 24h.
    yesterday_start = today_start - timedelta(days=1)
    yesterday_end = today_end - timedelta(days=1)
    yesterday_assessment = assessment_repo.get_for_day(
        user_id, yesterday_start, yesterday_end,
    )
    yesterday_summary = "(first assessment — no previous data)"
    if yesterday_assessment:
        yesterday_summary = (
            f"Yesterday: bank={yesterday_assessment.bank.state}, "
            f"accounts=[{', '.join(f'{a.account}:{a.balance}' for a in yesterday_assessment.accounts)}], "
            f"phase={yesterday_assessment.phase}. "
            f"Key: {', '.join(yesterday_assessment.key_factors[:2])}"
        )

    # ----- Step 9: Build athlete profile -----
    user_profile = _get_user_profile(db, user_id)
    athlete_profile = {
        "sport_category": user_profile.get("sport_category", "general fitness"),
        "training_age": fingerprint.training_age or "unknown",
        "sessions_per_week": user_profile.get("sessions_per_week", "unknown"),
    }

    # ----- Step 10: One LLM call — the assessment -----
    t0 = time.time()

    try:
        messages, response_model = build_morning_assessment_prompt(
            athlete_profile=athlete_profile,
            fingerprint=fingerprint.model_dump(),
            pre_check_results=pre_check_results,
            training_data_formatted=pre_computed.training_events_formatted or "(no data)",
            chronic_load_context=pre_computed.chronic_load_baseline or "(insufficient data)",
            today_data=today_data,
            deposit_nights=deposit_nights,
            systemic_signals=systemic_signals,
            active_patterns_formatted=patterns_formatted,
            warnings_list=pre_computed.warnings,
            yesterday_assessment_summary=yesterday_summary,
        )

        llm = get_llm_provider("openai")
        response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(response, dict):
            response = RecoveryAssessmentResponse(**response)

        elapsed_llm = (time.time() - t0) * 1000
        logger.info(
            "[RECOVERY-MORNING] LLM assessment completed in %.0fms", elapsed_llm,
        )

    except Exception as exc:
        elapsed_llm = (time.time() - t0) * 1000
        logger.error(
            "[RECOVERY-MORNING] LLM assessment failed in %.0fms: %s",
            elapsed_llm, exc,
        )
        return None

    # ----- Step 11: Validate output -----
    if not _validate_response(response):
        logger.error(
            "[RECOVERY-MORNING] Invalid LLM response for user %s", user_id,
        )
        return None

    # ----- Step 12: Build and store RecoveryAssessment -----
    assessment = RecoveryAssessment(
        user_id=user_id,
        assessment_date=now,
        accounts=[
            SubAccountBalance(
                account=a.account,
                balance=a.balance,
                trend=a.trend,
                confidence=a.confidence,
                status_label=a.status_label,
                detail=a.detail,
                last_trained=a.last_trained,
                exercises_involved=a.exercises_involved,
            )
            for a in response.accounts
        ],
        bank=BankStateAssessment(
            balance=response.bank.balance,
            state=response.bank.state,
            detail=response.bank.detail,
            systemic_signals_count=response.bank.systemic_signals_count,
        ),
        phase=response.phase,
        key_factors=response.key_factors,
        warnings=response.warnings,
        readiness=ReadinessRecommendation(
            recommendation=response.readiness.recommendation,
            peak_day_status=response.readiness.peak_day_status,
        ),
        narrative=response.narrative,
        confidence=response.confidence,
        data_completeness=pre_computed.data_completeness_score or 0.0,
        estimated_inputs=[],
        active_scenarios=pre_check_results["scenarios"].split(", "),
        # Don't persist pattern references when the subsystem is disabled —
        # the LLM may still hallucinate pattern IDs from its context even
        # though we fed it "(patterns disabled)", and we don't want stale
        # IDs polluting RecoveryAssessment docs.
        active_patterns_referenced=(
            response.patterns_referenced if _settings.PATTERNS_ENABLED else []
        ),
        contradictions_noted=response.contradictions_noted,
        user_self_report=response.user_self_report_acknowledgment,
        sleep_summary=response.sleep_summary,
        training_load_summary=response.training_load_summary,
        nutrition_summary=response.nutrition_summary,
        stress_summary=response.stress_summary,
        computed_at=now,
    )

    assessment_repo.create(assessment)

    elapsed_total = (time.time() - started_at) * 1000
    logger.info(
        "[RECOVERY-MORNING] Assessment stored for user %s: "
        "bank=%s, phase=%s, confidence=%s, %.0fms total",
        user_id,
        response.bank.state,
        response.phase,
        response.confidence,
        elapsed_total,
    )

    return assessment


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_deposit_nights(
    db: Any,
    user_id: str,
    now: datetime,
) -> str:
    """Build deposit quality context for the last 3 nights.

    Each "night" is a user-local calendar day, not a UTC day. We walk back
    from today's local day bounds to keep the trailing 3 nights aligned
    with the user's lived experience (midnight-to-midnight local).
    """
    lines = []

    # Today's local day bounds — everything else walks back from here in
    # 24-hour steps. 24h steps are valid because we converted to UTC
    # instants; DST transitions would shift by an hour but never cross a
    # day boundary.
    today_start, today_end = user_local_day_bounds(user_id, db, now)

    for night_offset in range(1, 4):
        night_label = f"Night {night_offset}"
        if night_offset == 1:
            night_label = "Night 1 (last night)"

        night_start = today_start - timedelta(days=night_offset)
        night_end = today_end - timedelta(days=night_offset)

        sleep = db["SleepEvent"].find_one(
            {
                "user_id": user_id,
                "event_date": {"$gte": night_start, "$lt": night_end},
            },
        )

        nutrition = db["CalorieEvent"].find_one(
            {
                "user_id": user_id,
                "event_date": {"$gte": night_start, "$lt": night_end},
            },
        )

        alcohol = db["AlcoholEvent"].find_one(
            {
                "user_id": user_id,
                "event_date": {"$gte": night_start, "$lt": night_end},
            },
        )

        stress = db["MentalStateEvent"].find_one(
            {
                "user_id": user_id,
                "event_date": {"$gte": night_start, "$lt": night_end},
            },
        )

        parts = [f"{night_label}:"]
        if sleep:
            parts.append(
                f"sleep {sleep.get('duration_hours', '?')}h, "
                f"quality {sleep.get('sleep_quality', '?')}/10"
            )
        else:
            parts.append("sleep: not logged")

        if alcohol:
            drinks = alcohol.get("total_standard_drinks", "?")
            parts.append(f"alcohol: {drinks} drinks")
        else:
            parts.append("alcohol: none")

        if stress:
            stress_level = stress.get("stress_level", "?")
            parts.append(f"stress: {stress_level}/10")
        else:
            parts.append("stress: not reported")

        if nutrition:
            cal = nutrition.get("total_calories", "?")
            protein = nutrition.get("total_protein_g", "?")
            parts.append(f"nutrition: {cal} cal, {protein}g protein")
        else:
            parts.append("nutrition: not logged")

        lines.append(" | ".join(parts))

    return "\n".join(lines)


def _determine_scenarios(
    baseline: Any,
    pre_computed: Any,
    now: datetime,
) -> str:
    """Determine which user scenarios are active."""
    scenarios = []

    # Check confidence level for cold start
    confidence = baseline.fingerprint.confidence
    if confidence == "cold_start":
        scenarios.append("A")
    elif confidence == "early":
        scenarios.append("B")
    else:
        scenarios.append("C")

    # Break detection
    if pre_computed.break_detected:
        scenarios.append("D")

    # Injury
    if pre_computed.active_injury_flags:
        scenarios.append("E")

    # Illness
    if pre_computed.active_illness:
        scenarios.append("F")

    # Menstrual tracking
    if pre_computed.menstrual_phase:
        scenarios.append("H")

    return ", ".join(scenarios) if scenarios else "C"


def _validate_response(response: RecoveryAssessmentResponse) -> bool:
    """Validate the LLM response has all required fields."""
    if not response.accounts or len(response.accounts) == 0:
        logger.error("[RECOVERY-MORNING] No sub-account balances in response")
        return False

    for account in response.accounts:
        if account.balance < 0 or account.balance > 100:
            logger.error(
                "[RECOVERY-MORNING] Invalid balance %d for %s",
                account.balance, account.account,
            )
            return False

    if not response.narrative:
        logger.error("[RECOVERY-MORNING] No narrative in response")
        return False

    valid_states = {"full", "moderate", "low", "depleted"}
    if response.bank.state not in valid_states:
        logger.error(
            "[RECOVERY-MORNING] Invalid bank state: %s", response.bank.state,
        )
        return False

    return True


def _get_user_profile(db: Any, user_id: str) -> dict[str, Any]:
    """Get user profile info."""
    doc = db["VoiceAIMemory"].find_one(
        {"user_id": user_id},
        {"user_profile": 1, "preferences": 1},
    )
    if not doc:
        return {}

    profile = doc.get("user_profile", {})
    preferences = doc.get("preferences", {})
    training_prefs = preferences.get("training", {})

    return {
        "sport_category": training_prefs.get("training_style", "general fitness"),
        "sessions_per_week": training_prefs.get("sessions_per_week", "unknown"),
    }
