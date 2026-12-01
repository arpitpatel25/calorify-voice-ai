"""
Nightly Job 3: Recovery Pre-computation — gathers data, runs pre-checks,
computes metrics, updates the personal fingerprint, and stores the
pre-computed context for the morning assessment trigger.

Follows the Recovery Engine Architecture specification:
- Steps 1-11 of the nightly flow
- Fingerprint update via LLM (daily)
- Pre-computed context stored on RecoveryEngineBaseline

Input: user_id + DB connection
Output: RecoveryPrecomputeResult
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.recovery_engine.repository import (
    RecoveryEngineBaselineRepository,
)
from calorify.app.recovery_engine.schema import (
    BankIndicators,
    PreComputedContext,
    SubAccountLoad,
)
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.nightly.recovery_assessment import (
    FingerprintUpdateResponse,
    build_fingerprint_update_prompt,
)

logger = logging.getLogger(__name__)


def _ensure_aware(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware (UTC). MongoDB strips tzinfo."""
    if dt is not None and isinstance(dt, datetime) and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _event_date(event: dict) -> datetime:
    """Get timezone-aware event_date from an event dict."""
    return _ensure_aware(event.get("event_date", datetime.min))


# ---------------------------------------------------------------------------
# Result Schema
# ---------------------------------------------------------------------------


class RecoveryPrecomputeResult(BaseModel):
    """Result of the nightly recovery pre-computation."""

    status: str = "pending"  # pending, completed, skipped, failed
    completed_at: Optional[datetime] = None
    fingerprint_updated: bool = False
    pre_computed_stored: bool = False
    training_events_count: int = 0
    data_completeness_score: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    duration_ms: int = 0
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------


def run_recovery_precompute(
    user_id: str,
    db: Any,
    now: Optional[datetime] = None,
) -> RecoveryPrecomputeResult:
    """Execute nightly recovery pre-computation for a single user.

    Args:
        user_id: The user to process.
        db: MongoDB database connection.
        now: Override current time (for testing with fixed timestamps).

    Returns:
        RecoveryPrecomputeResult with details.
    """
    started_at = time.time()
    result = RecoveryPrecomputeResult()
    errors: list[str] = []

    try:
        if now is None:
            now = datetime.now(timezone.utc)

        # Resolve the user's IANA timezone ONCE for the whole precompute
        # run. Every per-day bucket / date label below is in the user's
        # local timezone so the precomputed context reflects the user's
        # lived calendar days rather than UTC days.
        from calorify.core.utils import _resolve_user_tz, user_local_day_bounds

        user_tz = _resolve_user_tz(user_id, db)
        today_start_local, _today_end_local = user_local_day_bounds(
            user_id, db, now,
        )

        baseline_repo = RecoveryEngineBaselineRepository(db)

        # ----- Step 1: Check if baseline exists -----
        baseline = baseline_repo.get_by_user(user_id)
        if baseline is None or not baseline.onboarding_complete:
            logger.info(
                "[RECOVERY-PRECOMPUTE] No baseline or onboarding incomplete "
                "for user %s, skipping",
                user_id,
            )
            result.status = "skipped"
            result.completed_at = now
            result.duration_ms = round((time.time() - started_at) * 1000)
            return result

        # ----- Step 2: Fetch all data -----
        logger.info(
            "[RECOVERY-PRECOMPUTE] Gathering data for user %s", user_id,
        )

        # Training events — last 21 days
        training_cutoff = now - timedelta(days=21)
        training_events = list(db["TrainingEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": training_cutoff}},
            sort=[("event_date", -1)],
        ))
        result.training_events_count = len(training_events)

        # Sleep events — last 7 days
        wellness_cutoff = now - timedelta(days=7)
        sleep_events = list(db["SleepEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
            sort=[("event_date", -1)],
        ))

        # Recovery check-ins — last 7 days
        recovery_checkins = list(db["RecoveryCheckin"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
            sort=[("event_date", -1)],
        ))

        # Energy events — last 7 days
        energy_events = list(db["EnergyEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
            sort=[("event_date", -1)],
        ))

        # Nutrition events — last 7 days
        nutrition_events = list(db["CalorieEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
            sort=[("event_date", -1)],
        ))

        # Context events — last 7 days
        mental_state_events = list(db["MentalStateEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        contextual_events = list(db["ContextualEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        illness_events = list(db["IllnessEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        injury_events = list(db["InjuryEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        caffeine_events = list(db["CaffeineEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        alcohol_events = list(db["AlcoholEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))
        menstrual_events = list(db["MenstrualCycleEvent"].find(
            {"user_id": user_id, "event_date": {"$gte": wellness_cutoff}},
        ))

        # Performance summaries — last 21 days
        performance_summaries = []
        workout_convos = db["Conversation"].find(
            {
                "user_id": user_id,
                "mode": "workout",
                "started_at": {"$gte": training_cutoff},
                "performance_summary": {"$exists": True, "$ne": None},
            },
            {"performance_summary": 1, "started_at": 1},
            sort=[("started_at", -1)],
        )
        for conv in workout_convos:
            if conv.get("performance_summary"):
                performance_summaries.append(conv["performance_summary"])

        # Active patterns — skipped entirely when the subsystem is
        # disabled so we don't pad the fingerprint-update prompt with
        # pattern text that the LLM would then be charged tokens to
        # parse.
        from calorify.core.config import settings as _settings

        active_patterns: list[dict] = []
        if _settings.PATTERNS_ENABLED:
            active_patterns_doc = db["UserActivePatterns"].find_one(
                {"user_id": user_id},
            )
            if active_patterns_doc:
                for inst in active_patterns_doc.get("active_patterns", []):
                    if inst.get("status") == "tracking":
                        # Fetch parent pattern for context
                        pattern = db["Pattern"].find_one(
                            {"pattern_id": inst.get("pattern_id")},
                            {"pattern_name": 1, "pattern_description": 1,
                             "modules_involved": 1, "confidence": 1},
                        )
                        if pattern:
                            active_patterns.append({
                                "pattern_name": pattern.get("pattern_name"),
                                "confidence": pattern.get("confidence"),
                                "modules": pattern.get("modules_involved", []),
                                "instance_status": inst.get("status"),
                            })

        # ----- Step 3: Run pre-checks -----
        logger.info("[RECOVERY-PRECOMPUTE] Running pre-checks")

        # 3a: Injury check
        active_injury_flags = []
        for ie in injury_events:
            status = ie.get("status", "")
            if status in ("new", "active", "recovering"):
                body_part = ie.get("body_part", "unknown")
                pain = ie.get("pain_level", "?")
                active_injury_flags.append(
                    f"{body_part} ({status}, pain {pain}/10)"
                )

        # 3b: Illness check
        active_illness = False
        for ill in illness_events:
            status = ill.get("status", "")
            if status in ("onset", "active"):
                active_illness = True
                break

        # 3c: Break detection
        break_detected = False
        detraining_adjustment = None
        if training_events:
            sorted_dates = sorted(
                [_event_date(e) for e in training_events], reverse=True,
            )
            # Check for 7+ day gap
            for i in range(len(sorted_dates) - 1):
                gap = (sorted_dates[i] - sorted_dates[i + 1]).days
                if gap >= 7:
                    break_detected = True
                    training_age = baseline.fingerprint.training_age or "intermediate"
                    detraining_adj = _estimate_detraining(training_age, gap)
                    detraining_adjustment = detraining_adj
                    break
        else:
            # No training events at all in 21 days
            break_detected = True
            detraining_adjustment = "No training data in 21 days — significant detraining likely"

        # 3d: Menstrual phase
        menstrual_phase = None
        menstrual_phase_modifier = None
        period_starts = [
            e for e in menstrual_events
            if e.get("event_type") == "period_start"
        ]
        if period_starts:
            last_period = max(period_starts, key=lambda x: _event_date(x))
            days_since = (now - _event_date(last_period)).days
            menstrual_phase, menstrual_phase_modifier = _calculate_menstrual_phase(
                days_since,
            )

        # ----- Step 4: Compute acute:chronic ratio -----
        acute_chronic_ratio = _compute_acute_chronic_ratio(
            training_events, now,
        )
        warnings: list[str] = []
        if acute_chronic_ratio is not None and acute_chronic_ratio > 1.3:
            warnings.append(
                f"Acute:chronic ratio {acute_chronic_ratio:.2f} — "
                f"injury risk {'elevated' if acute_chronic_ratio <= 1.5 else 'high'}"
            )

        # Check for deload overdue (weekly)
        weeks_high_load = _count_consecutive_high_load_weeks(
            training_events, now, today_start_local,
        )
        if weeks_high_load >= 3:
            warnings.append(
                f"Deload may be overdue — {weeks_high_load} weeks of "
                f"consistent high load"
            )

        # Check for consecutive hard DAYS (within last 7 days)
        consecutive_hard_days = _count_consecutive_hard_days(
            training_events, now, user_tz,
        )
        if consecutive_hard_days >= 4:
            warnings.append(
                f"Overreaching risk — {consecutive_hard_days} consecutive "
                f"hard sessions (RPE 7+) without a rest day"
            )

        # Check for chronic poor sleep (last 4+ nights)
        if len(sleep_events) >= 4:
            recent_sleep = sorted(
                sleep_events, key=lambda x: _event_date(x), reverse=True,
            )[:4]
            poor_sleep_streak = sum(
                1 for s in recent_sleep
                if (s.get("duration_hours") or 7) < 6
                or (s.get("sleep_quality") or 5) <= 3
            )
            if poor_sleep_streak >= 3:
                warnings.append(
                    f"Chronic poor sleep — {poor_sleep_streak} of last "
                    f"4 nights were short or low quality"
                )

        # Check for declining energy trend
        if len(energy_events) >= 3:
            recent_energy = sorted(
                energy_events, key=lambda x: _event_date(x), reverse=True,
            )[:4]
            energy_levels = [
                e.get("energy_level", 5) for e in recent_energy
            ]
            if all(level <= 4 for level in energy_levels):
                warnings.append(
                    "Sustained low energy — last several check-ins "
                    "all below 5/10"
                )

        # ----- Step 5: Compute data completeness -----
        expected_inputs = 7 + 7 + 7 + 7  # sleep, energy, nutrition, training (7 days each)
        available_inputs = (
            len(sleep_events) + len(energy_events)
            + min(len(nutrition_events), 7) + min(len(training_events), 7)
        )
        data_completeness = min(1.0, available_inputs / max(expected_inputs, 1))
        result.data_completeness_score = round(data_completeness, 2)

        # ----- Step 6: Format data for LLM and storage -----
        # user_tz was resolved at the top of this function and is reused
        # for every per-event date label below so the LLM context matches
        # the user's lived calendar days.
        training_formatted = _format_training_events(training_events, user_tz)
        wellness_formatted = _format_wellness_data(
            sleep_events, energy_events, recovery_checkins,
            nutrition_events, mental_state_events, contextual_events,
            caffeine_events, alcohol_events,
            user_tz,
        )
        performance_formatted = _format_performance_summaries(
            performance_summaries,
        )
        patterns_formatted = _format_active_patterns(active_patterns)

        # ----- Step 7: Update fingerprint (LLM call) -----
        logger.info("[RECOVERY-PRECOMPUTE] Updating fingerprint via LLM")
        t0 = time.time()

        try:
            # Build athlete profile from available data
            user_profile = _get_user_profile(db, user_id)
            athlete_profile = {
                "sport_category": user_profile.get("sport_category", "general fitness"),
                "training_age_description": baseline.fingerprint.training_age or "unknown",
                "sessions_per_week": _count_weekly_sessions(training_events, now),
                "training_phase": baseline.pre_computed.training_phase
                if baseline.pre_computed
                else "undetermined",
            }

            current_fp = baseline.fingerprint.model_dump()

            messages, response_model = build_fingerprint_update_prompt(
                athlete_profile=athlete_profile,
                current_fingerprint=current_fp,
                training_events_formatted=training_formatted,
                wellness_data_formatted=wellness_formatted,
                performance_summaries_formatted=performance_formatted,
            )

            llm = get_llm_provider("openai")
            fp_response = llm.complete_structured(
                messages=messages,
                response_model=response_model,
            )

            if isinstance(fp_response, dict):
                fp_response = FingerprintUpdateResponse(**fp_response)

            # Apply fingerprint updates
            fp_update = {
                "deposit_rate": fp_response.deposit_rate.value,
                "debt_tolerance": fp_response.debt_tolerance.value,
                "recovery_curve_shape": fp_response.recovery_curve_shape.value,
                "sleep_sensitivity": fp_response.sleep_sensitivity.value,
                "systemic_bleed_rate": fp_response.systemic_bleed_rate.value,
                "bank_strength": fp_response.bank_strength.value,
                "training_age": fp_response.training_age.value,
                "stress_sensitivity": fp_response.stress_sensitivity.value,
                "plateau_threshold_weeks": fp_response.plateau_threshold_weeks,
                "confidence": fp_response.confidence,
                "raw_assessment": fp_response.raw_assessment,
            }

            baseline_repo.update_fingerprint(user_id, fp_update)
            result.fingerprint_updated = True

            elapsed_fp = (time.time() - t0) * 1000
            logger.info(
                "[RECOVERY-PRECOMPUTE] Fingerprint updated in %.0fms: %s",
                elapsed_fp,
                fp_response.raw_assessment[:100] if fp_response.raw_assessment else "no summary",
            )

        except Exception as fp_err:
            elapsed_fp = (time.time() - t0) * 1000
            logger.error(
                "[RECOVERY-PRECOMPUTE] Fingerprint update failed in %.0fms: %s",
                elapsed_fp, fp_err,
            )
            errors.append(f"Fingerprint update failed: {fp_err}")

        # ----- Step 8: Build and store pre-computed context -----
        # Compute bank indicators
        bank_indicators = _compute_bank_indicators(
            training_events, energy_events, sleep_events, now,
        )

        # Compute chronic load baseline
        chronic_load = _compute_chronic_load_summary(training_events, now)

        # Detect training phase from volume trends
        training_phase = _detect_training_phase(training_events, now)

        pre_computed = PreComputedContext(
            sub_account_loads=[],  # Will be computed by morning LLM
            bank_indicators=bank_indicators,
            chronic_load_baseline=chronic_load,
            acute_chronic_ratio=acute_chronic_ratio,
            training_phase=training_phase,
            training_phase_reasoning=None,
            warnings=warnings,
            warning_details=warnings,
            active_injury_flags=active_injury_flags,
            active_illness=active_illness,
            menstrual_phase=menstrual_phase,
            menstrual_phase_modifier=menstrual_phase_modifier,
            break_detected=break_detected,
            detraining_adjustment=detraining_adjustment,
            recent_performance_summaries=performance_summaries[:5],
            data_completeness_score=data_completeness,
            training_events_formatted=training_formatted,
            sleep_data_formatted=_format_sleep_only(sleep_events, user_tz),
            nutrition_data_formatted=_format_nutrition_only(
                nutrition_events, user_tz,
            ),
            wellness_data_formatted=wellness_formatted,
            stress_context_formatted=_format_stress_context(
                mental_state_events, contextual_events, user_tz,
            ),
            caffeine_data_formatted=_format_caffeine(caffeine_events, user_tz),
            alcohol_data_formatted=_format_alcohol(alcohol_events, user_tz),
            active_patterns_formatted=patterns_formatted,
            computed_at=now,
        )

        baseline_repo.update_pre_computed(
            user_id, pre_computed.model_dump(),
        )
        result.pre_computed_stored = True
        result.warnings = warnings

        # ----- Build result -----
        result.status = "completed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        result.duration_ms = round(elapsed)

        logger.info(
            "[RECOVERY-PRECOMPUTE] Complete for user %s: "
            "fingerprint=%s, %d training events, completeness=%.0f%%, "
            "%d warnings, %.0fms",
            user_id,
            result.fingerprint_updated,
            result.training_events_count,
            data_completeness * 100,
            len(warnings),
            elapsed,
        )

    except Exception as exc:
        logger.exception("[RECOVERY-PRECOMPUTE] Failed for user %s", user_id)
        result.status = "failed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Job failed: {exc}"]
        result.duration_ms = round((time.time() - started_at) * 1000)

    return result


# ---------------------------------------------------------------------------
# Pre-check Helpers
# ---------------------------------------------------------------------------


def _estimate_detraining(training_age: str, gap_days: int) -> str:
    """Estimate detraining impact based on training age and gap length."""
    if training_age == "beginner":
        if gap_days >= 14:
            return f"{gap_days}-day break. Beginner: ~20-30% limit reduction estimated."
        return f"{gap_days}-day break. Beginner: moderate limit reduction."
    elif training_age == "intermediate":
        if gap_days >= 14:
            return f"{gap_days}-day break. Intermediate: ~10-15% limit reduction."
        return f"{gap_days}-day break. Intermediate: minor limit reduction."
    elif training_age == "advanced":
        if gap_days >= 21:
            return f"{gap_days}-day break. Advanced: ~5-10% limit reduction."
        return f"{gap_days}-day break. Advanced: minimal limit reduction."
    else:  # elite
        return f"{gap_days}-day break. Elite: very minimal limit reduction (~2-3%)."


def _calculate_menstrual_phase(
    days_since_period: int,
) -> tuple[str, str]:
    """Calculate menstrual phase and modifier from days since last period."""
    if days_since_period <= 0 or days_since_period > 35:
        return "unknown", "none"

    if days_since_period <= 5:
        return "menstrual", "-20-30% deposit, highest fatigue sensitivity"
    elif days_since_period <= 13:
        return "follicular", "+10-15% deposit, lower fatigue sensitivity"
    elif days_since_period <= 15:
        return "ovulation", "+15-20% deposit, lowest fatigue sensitivity"
    elif days_since_period <= 26:
        return "luteal", "-10-20% deposit, higher fatigue sensitivity"
    else:
        return "menstrual", "-20-30% deposit, highest fatigue sensitivity"


# ---------------------------------------------------------------------------
# Computation Helpers
# ---------------------------------------------------------------------------


def _compute_acute_chronic_ratio(
    training_events: list[dict],
    now: datetime,
) -> Optional[float]:
    """Compute acute:chronic training load ratio."""
    if not training_events:
        return None

    # Acute = last 7 days
    acute_cutoff = now - timedelta(days=7)
    acute_volume = sum(
        _estimate_session_volume(e)
        for e in training_events
        if _event_date(e) >= acute_cutoff
    )

    # Chronic = average weekly volume over available data (up to 6 weeks)
    chronic_cutoff = now - timedelta(days=42)
    chronic_events = [
        e for e in training_events
        if _event_date(e) >= chronic_cutoff
    ]

    if not chronic_events:
        return None

    total_chronic_volume = sum(
        _estimate_session_volume(e) for e in chronic_events
    )
    weeks_of_data = max(
        1,
        min(6, (now - min(_event_date(e) for e in chronic_events)).days / 7),
    )
    avg_weekly_volume = total_chronic_volume / weeks_of_data

    if avg_weekly_volume == 0:
        return None

    return round(acute_volume / avg_weekly_volume, 2)


def _estimate_session_volume(event: dict) -> float:
    """Estimate training volume from a session event."""
    # Try strength data first
    strength = event.get("strength_data", {})
    if strength:
        total_vol = strength.get("total_volume_kg")
        if total_vol:
            return float(total_vol)
        # Estimate from exercises
        exercises = strength.get("exercises", [])
        vol = 0.0
        for ex in exercises:
            for s in ex.get("sets", []):
                reps = s.get("reps", 0) or 0
                weight = s.get("weight_kg", 0) or 0
                vol += reps * weight
        if vol > 0:
            return vol

    # Try cardio data
    cardio = event.get("cardio_data", {})
    if cardio:
        distance = cardio.get("total_distance_km")
        if distance:
            return float(distance) * 100  # Normalize to comparable scale

    # Fallback: use duration as proxy
    duration = event.get("duration_minutes", 0) or 0
    rpe = event.get("rpe", 5) or 5
    return float(duration * rpe)


def _count_consecutive_hard_days(
    training_events: list[dict],
    now: datetime,
    tz,
) -> int:
    """Count consecutive hard training days (RPE 7+) going back from today.

    "Day" is the user's local calendar day — otherwise two sessions
    logged at 23:30 local and 00:30 local on back-to-back nights would
    collapse to a single UTC day, under-counting consecutive hard days.
    """
    if not training_events:
        return 0

    # Get dates of hard sessions in the last 10 days, bucketed by user-local day
    cutoff = now - timedelta(days=10)
    hard_dates = set()
    for e in training_events:
        ed = _event_date(e)
        if ed >= cutoff and (e.get("rpe") or 0) >= 7:
            if ed.tzinfo is None:
                ed = ed.replace(tzinfo=timezone.utc)
            hard_dates.add(ed.astimezone(tz).date())

    if not hard_dates:
        return 0

    # Count consecutive days going back from yesterday (user-local)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    consecutive = 0
    check_date = (now.astimezone(tz) - timedelta(days=1)).date()

    for _ in range(10):
        if check_date in hard_dates:
            consecutive += 1
            check_date -= timedelta(days=1)
        else:
            break

    return consecutive


def _count_consecutive_high_load_weeks(
    training_events: list[dict],
    now: datetime,
    today_start: datetime,
) -> int:
    """Count consecutive weeks of high training load.

    ``today_start`` is the user's local day-start (a UTC instant) so the
    week boundaries align with the user's calendar, not UTC. Otherwise
    events at the week boundary would shift between buckets depending on
    the user's timezone offset.
    """
    if not training_events:
        return 0

    weeks_checked = 0
    consecutive = 0

    for week_offset in range(6):
        week_start = today_start - timedelta(days=7 * (week_offset + 1))
        week_end = today_start - timedelta(days=7 * week_offset)

        week_events = [
            e for e in training_events
            if week_start <= _event_date(e) < week_end
        ]

        if len(week_events) >= 3:  # At least 3 sessions = active week
            high_rpe = sum(
                1 for e in week_events
                if (e.get("rpe") or 0) >= 7
            )
            if high_rpe >= 2:  # At least 2 hard sessions
                consecutive += 1
            else:
                break
        else:
            break

        weeks_checked += 1

    return consecutive


def _count_weekly_sessions(
    training_events: list[dict],
    now: datetime,
) -> int:
    """Count average sessions per week from recent data."""
    if not training_events:
        return 0

    recent_cutoff = now - timedelta(days=21)
    recent = [e for e in training_events if _event_date(e) >= recent_cutoff]

    if not recent:
        return 0

    days_span = max(1, (now - min(_event_date(e) for e in recent)).days)
    weeks = max(1, days_span / 7)
    return round(len(recent) / weeks)


def _compute_bank_indicators(
    training_events: list[dict],
    energy_events: list[dict],
    sleep_events: list[dict],
    now: datetime,
) -> BankIndicators:
    """Compute systemic fatigue indicators."""
    indicators = BankIndicators()

    # Consecutive hard days
    recent_cutoff = now - timedelta(days=7)
    recent_training = sorted(
        [e for e in training_events if _event_date(e) >= recent_cutoff],
        key=lambda x: _event_date(x),
        reverse=True,
    )

    consecutive = 0
    for e in recent_training:
        if (e.get("rpe") or 0) >= 7:
            consecutive += 1
        else:
            break
    indicators.consecutive_hard_days = consecutive

    # Motivation/energy trend
    if energy_events and len(energy_events) >= 3:
        recent_energy = [
            e.get("energy_level", 5)
            for e in sorted(energy_events, key=lambda x: _event_date(x))[-3:]
        ]
        if all(recent_energy[i] >= recent_energy[i + 1] for i in range(len(recent_energy) - 1)):
            indicators.motivation_trend = "declining"
        elif all(recent_energy[i] <= recent_energy[i + 1] for i in range(len(recent_energy) - 1)):
            indicators.motivation_trend = "good"
        else:
            indicators.motivation_trend = "stable"

    # Sleep/deposit quality trend
    if sleep_events and len(sleep_events) >= 3:
        recent_sleep = sorted(sleep_events, key=lambda x: _event_date(x))[-3:]
        avg_quality = sum(
            e.get("sleep_quality", 3) or 3 for e in recent_sleep
        ) / len(recent_sleep)
        if avg_quality >= 7:
            indicators.deposit_quality_trend = "strong"
        elif avg_quality >= 5:
            indicators.deposit_quality_trend = "adequate"
        elif avg_quality >= 3:
            indicators.deposit_quality_trend = "poor"
        else:
            indicators.deposit_quality_trend = "very_poor"

    # Estimate bank state
    signals = 0
    if consecutive >= 3:
        signals += 1
    if indicators.motivation_trend == "declining":
        signals += 1
    if indicators.deposit_quality_trend in ("poor", "very_poor"):
        signals += 1

    if signals == 0:
        indicators.bank_state_estimate = "full"
    elif signals <= 2:
        indicators.bank_state_estimate = "moderate"
    elif signals <= 4:
        indicators.bank_state_estimate = "low"
    else:
        indicators.bank_state_estimate = "depleted"

    return indicators


def _compute_chronic_load_summary(
    training_events: list[dict],
    now: datetime,
) -> str:
    """Compute a text summary of chronic training load."""
    if not training_events:
        return "(no training data)"

    recent_cutoff = now - timedelta(days=28)
    recent = [e for e in training_events if _event_date(e) >= recent_cutoff]

    if not recent:
        return "(no recent training data)"

    weeks = max(1, (now - min(_event_date(e) for e in recent)).days / 7)
    sessions_per_week = round(len(recent) / weeks, 1)
    total_volume = sum(_estimate_session_volume(e) for e in recent)
    avg_weekly_volume = round(total_volume / weeks)

    return (
        f"{sessions_per_week} sessions/week average, "
        f"~{avg_weekly_volume} volume units/week "
        f"(over {round(weeks)} weeks of data)"
    )


def _detect_training_phase(
    training_events: list[dict],
    now: datetime,
) -> str:
    """Detect training phase from volume trends."""
    if len(training_events) < 7:
        return "undetermined"

    # Compare this week vs last 3 weeks average
    this_week_cutoff = now - timedelta(days=7)
    prev_weeks_cutoff = now - timedelta(days=28)

    this_week = [
        e for e in training_events
        if _event_date(e) >= this_week_cutoff
    ]
    prev_weeks = [
        e for e in training_events
        if prev_weeks_cutoff <= _event_date(e) < this_week_cutoff
    ]

    if not prev_weeks:
        return "undetermined"

    this_vol = sum(_estimate_session_volume(e) for e in this_week)
    prev_vol = sum(_estimate_session_volume(e) for e in prev_weeks)
    prev_weeks_count = max(1, (this_week_cutoff - prev_weeks_cutoff).days / 7)
    prev_avg = prev_vol / prev_weeks_count

    if prev_avg == 0:
        return "undetermined"

    ratio = this_vol / prev_avg

    if ratio < 0.5:
        return "deload"
    elif ratio < 0.8:
        return "maintenance"
    elif ratio <= 1.2:
        return "maintenance"
    elif ratio <= 1.4:
        return "accumulation"
    else:
        return "overreaching"


# ---------------------------------------------------------------------------
# Data Formatting Helpers
# ---------------------------------------------------------------------------

_STRIP_FIELDS = {
    "_id", "user_id", "conversation_id", "module", "source",
    "created_at", "updated_at", "version", "deleted", "processed",
    "logged_via", "timestamp",
}


def _clean_event(event: dict) -> dict:
    """Strip internal fields from an event for LLM consumption."""
    return {
        k: (v.isoformat() if isinstance(v, datetime) else v)
        for k, v in event.items()
        if k not in _STRIP_FIELDS
    }


def _fmt_local_date(value: Any, tz) -> str:
    """Format a datetime as ``YYYY-MM-DD`` in the user's local timezone.

    Pass-through for non-datetime values so callers can use the helper
    uniformly against dict lookups that may return a placeholder like
    ``"unknown"`` / ``"?"``.
    """
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(tz).strftime("%Y-%m-%d")
    return str(value)


def _format_training_events(events: list[dict], tz) -> str:
    """Format training events for the LLM prompt."""
    if not events:
        return "(no training events)"

    lines = []
    for event in events:
        cleaned = _clean_event(event)
        date = _fmt_local_date(event.get("event_date", "unknown"), tz)
        lines.append(f"\n--- {date} ---")
        lines.append(json.dumps(cleaned, default=str, ensure_ascii=False))

    return "\n".join(lines)


def _format_wellness_data(
    sleep: list[dict],
    energy: list[dict],
    recovery: list[dict],
    nutrition: list[dict],
    mental: list[dict],
    contextual: list[dict],
    caffeine: list[dict],
    alcohol: list[dict],
    tz,
) -> str:
    """Format all wellness data for the fingerprint prompt."""
    sections = []

    if sleep:
        sections.append("SLEEP:")
        for e in sleep:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            dur = e.get("duration_hours", "?")
            qual = e.get("sleep_quality", "?")
            sections.append(f"  {date}: {dur}h, quality {qual}/10")

    if energy:
        sections.append("\nENERGY:")
        for e in energy:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            level = e.get("energy_level", "?")
            sections.append(f"  {date}: {level}/10")

    if recovery:
        sections.append("\nRECOVERY CHECK-INS:")
        for e in recovery:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            soreness = e.get("overall_soreness", "?")
            fatigue = e.get("overall_fatigue", "?")
            readiness = e.get("readiness_to_train", "?")
            areas = e.get("soreness_areas", [])
            area_text = ", ".join(
                f"{a.get('body_part', '?')}:{a.get('severity', '?')}"
                for a in areas
            ) if areas else "none"
            sections.append(
                f"  {date}: soreness {soreness}/10, fatigue {fatigue}/10, "
                f"readiness {readiness}/10, areas: {area_text}"
            )

    if nutrition:
        sections.append("\nNUTRITION (daily summaries):")
        for e in nutrition[:7]:  # Last 7 days max
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            cal = e.get("total_calories", "?")
            protein = e.get("total_protein_g", "?")
            sections.append(f"  {date}: {cal} cal, {protein}g protein")

    if mental:
        sections.append("\nSTRESS/MOOD:")
        for e in mental:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            stress = e.get("stress_level", "?")
            mood = e.get("mood", "?")
            sections.append(f"  {date}: stress {stress}/10, mood {mood}/10")

    if caffeine:
        sections.append("\nCAFFEINE:")
        for e in caffeine:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            source = e.get("source", "?")
            time_c = e.get("time_consumed", "?")
            sections.append(f"  {date}: {source} at {time_c}")

    if alcohol:
        sections.append("\nALCOHOL:")
        for e in alcohol:
            date = _fmt_local_date(e.get("event_date", "?"), tz)
            drinks = e.get("total_standard_drinks", "?")
            sections.append(f"  {date}: {drinks} standard drinks")

    return "\n".join(sections) if sections else "(no wellness data)"


def _format_performance_summaries(summaries: list[str]) -> str:
    """Format performance summaries for the prompt."""
    if not summaries:
        return "(no performance summaries)"
    return "\n\n".join(f"Session {i+1}: {s}" for i, s in enumerate(summaries[:5]))


def _format_active_patterns(patterns: list[dict]) -> str:
    """Format active patterns for the prompt."""
    if not patterns:
        return "(no active patterns)"
    lines = []
    for p in patterns:
        lines.append(
            f"- {p.get('pattern_name', '?')} "
            f"(confidence: {p.get('confidence', '?')}, "
            f"modules: {', '.join(p.get('modules', []))})"
        )
    return "\n".join(lines)


def _format_sleep_only(events: list[dict], tz) -> str:
    """Format just sleep events."""
    if not events:
        return "(no sleep data)"
    lines = []
    for e in events:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        dur = e.get("duration_hours", "?")
        qual = e.get("sleep_quality", "?")
        lines.append(f"{date}: {dur}h, quality {qual}/10")
    return "\n".join(lines)


def _format_nutrition_only(events: list[dict], tz) -> str:
    """Format just nutrition events."""
    if not events:
        return "(no nutrition data)"
    lines = []
    for e in events[:7]:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        cal = e.get("total_calories", "?")
        protein = e.get("total_protein_g", "?")
        lines.append(f"{date}: {cal} cal, {protein}g protein")
    return "\n".join(lines)


def _format_stress_context(
    mental: list[dict],
    contextual: list[dict],
    tz,
) -> str:
    """Format stress and contextual events."""
    lines = []
    for e in mental:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        stress = e.get("stress_level", "?")
        lines.append(f"{date}: stress {stress}/10")

    for e in contextual:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        ctx_type = e.get("context_type", "?")
        desc = e.get("description", "")
        lines.append(f"{date}: {ctx_type} — {desc[:80]}")

    return "\n".join(lines) if lines else "(no stress/context data)"


def _format_caffeine(events: list[dict], tz) -> str:
    """Format caffeine events."""
    if not events:
        return "(no caffeine data)"
    lines = []
    for e in events:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        source = e.get("source", "coffee")
        time_c = e.get("time_consumed", "?")
        lines.append(f"{date}: {source} at {time_c}")
    return "\n".join(lines)


def _format_alcohol(events: list[dict], tz) -> str:
    """Format alcohol events."""
    if not events:
        return "(no alcohol data)"
    lines = []
    for e in events:
        date = _fmt_local_date(e.get("event_date", "?"), tz)
        drinks = e.get("total_standard_drinks", "?")
        lines.append(f"{date}: {drinks} standard drinks")
    return "\n".join(lines)


def _get_user_profile(db: Any, user_id: str) -> dict[str, Any]:
    """Get user profile info from VoiceAIMemory."""
    doc = db["VoiceAIMemory"].find_one(
        {"user_id": user_id},
        {"user_profile": 1, "preferences": 1},
    )
    if not doc:
        return {}

    profile = doc.get("user_profile", {})
    preferences = doc.get("preferences", {})

    return {
        "sport_category": preferences.get("training", {}).get(
            "training_style", "general fitness",
        ),
        "name": profile.get("name", ""),
        "age": profile.get("age"),
        "gender": profile.get("gender"),
    }
