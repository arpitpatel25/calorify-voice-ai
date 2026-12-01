"""
Prompt builders for the Recovery Engine.

Two prompts:
1. Nightly Fingerprint Update — updates the 9 personal recovery parameters
2. Morning Recovery Assessment — produces the daily recovery assessment

Both follow the Recovery Engine Runbook specification exactly.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured Output Models (for OpenAI structured output)
# ---------------------------------------------------------------------------


class FingerprintParameterUpdate(BaseModel):
    """A single fingerprint parameter with evidence."""

    value: str = Field(description="The parameter value")
    evidence: str = Field(
        description="One sentence explaining why, referencing specific data",
    )


class FingerprintUpdateResponse(BaseModel):
    """LLM response for nightly fingerprint update."""

    deposit_rate: FingerprintParameterUpdate
    debt_tolerance: FingerprintParameterUpdate
    recovery_curve_shape: FingerprintParameterUpdate
    sleep_sensitivity: FingerprintParameterUpdate
    systemic_bleed_rate: FingerprintParameterUpdate
    bank_strength: FingerprintParameterUpdate
    training_age: FingerprintParameterUpdate
    stress_sensitivity: FingerprintParameterUpdate
    plateau_threshold_weeks: int = Field(
        default=4,
        description="Weeks of flat load before under-stimulation flag",
    )
    confidence: str = Field(
        description="cold_start / early / established",
    )
    raw_assessment: str = Field(
        description="2-3 sentence summary of this athlete's recovery profile",
    )


class SubAccountAssessment(BaseModel):
    """Recovery balance for a single sub-account."""

    account: str = Field(
        description="lower_body / upper_body / core / cardiovascular",
    )
    balance: int = Field(
        ge=0, le=100,
        description="Recovery balance 0-100",
    )
    trend: str = Field(description="rising / stable / declining")
    confidence: str = Field(description="high / medium / low")
    status_label: str = Field(
        description=(
            "well_recovered / moderately_recovered / partially_recovered "
            "/ significantly_fatigued / depleted"
        ),
    )
    detail: str = Field(
        description=(
            "Specific reason for this balance. Reference actual data: "
            "'Heavy squats 24h ago, typically need 48h. Soreness 4/10 reported.'"
        ),
    )
    last_trained: Optional[str] = Field(
        None, description="When this account was last trained: '2 days ago'",
    )
    exercises_involved: list[str] = Field(
        default_factory=list,
        description="Exercises that loaded this account recently",
    )


class BankAssessment(BaseModel):
    """Systemic recovery state."""

    balance: int = Field(ge=0, le=100)
    state: str = Field(description="full / moderate / low / depleted")
    detail: str = Field(
        description="Why: '3 consecutive hard days + poor sleep trend'",
    )
    systemic_signals_count: int = Field(
        description="Number of systemic fatigue signals detected",
    )


class ReadinessOutput(BaseModel):
    """What this means for today's training."""

    recommendation: str = Field(
        description=(
            "Plain language recommendation: 'Upper body is fresh — good day "
            "for pressing. Legs need another day.'"
        ),
    )
    peak_day_status: Optional[str] = Field(
        None, description="on_track / at_risk / off_track / null",
    )


class RecoveryAssessmentResponse(BaseModel):
    """LLM response for the morning recovery assessment."""

    accounts: list[SubAccountAssessment] = Field(
        description="Four sub-accounts: lower_body, upper_body, core, cardiovascular",
    )
    bank: BankAssessment
    phase: str = Field(
        description=(
            "accumulation / overreaching / deload / peak / maintenance / undetermined"
        ),
    )
    key_factors: list[str] = Field(
        description="3-5 most important signals driving today's assessment",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Human-readable warning descriptions",
    )
    readiness: ReadinessOutput
    confidence: str = Field(description="high / medium / low")
    data_completeness_note: Optional[str] = Field(
        None,
        description="Note about estimated or missing data",
    )
    contradictions_noted: Optional[str] = Field(
        None,
        description="If signals conflict, note them here",
    )
    patterns_referenced: list[str] = Field(
        default_factory=list,
        description="Pattern IDs referenced in the assessment",
    )
    user_self_report_acknowledgment: Optional[str] = Field(
        None,
        description="Acknowledge what the user said: 'You said you feel decent today'",
    )
    sleep_summary: str = Field(
        description="Brief: '7h, quality 4/5, freshness 3/5'",
    )
    training_load_summary: str = Field(
        description="Brief: '4 sessions in 5 days, heavy legs yesterday'",
    )
    nutrition_summary: Optional[str] = Field(
        None, description="Brief nutrition context",
    )
    stress_summary: Optional[str] = Field(
        None, description="Brief stress/external context",
    )
    narrative: str = Field(
        description=(
            "150-250 words. Grounded in athlete's own data. No numerical scores. "
            "Structure: 1) Overall systemic state, 2) Per-account summary, "
            "3) Key insight, 4) Readiness line, 5) Peak day line if applicable."
        ),
    )


# ---------------------------------------------------------------------------
# System Prompts
# ---------------------------------------------------------------------------


FINGERPRINT_SYSTEM_PROMPT = (
    "You are the recovery parameter analyst for CalorifyAI. Your job is to "
    "analyze an athlete's recent training and wellness data and update their "
    "personal recovery fingerprint — a set of parameters that describe how "
    "this specific individual recovers from training.\n\n"
    "You are not assessing today's recovery. You are characterizing this "
    "person's recovery PROFILE based on observed patterns in their data. "
    "Think like a coach who has been watching this athlete for weeks and is "
    "updating their notes on how this person's body works.\n\n"
    "Be evidence-based. Every parameter value must be traceable to specific "
    "patterns in the data. When data is insufficient, retain the current value "
    "rather than guessing. When observed data contradicts the current value, "
    "update it."
)


ASSESSMENT_SYSTEM_PROMPT = (
    "You are the recovery assessment engine for CalorifyAI. You assess an "
    "athlete's recovery state every morning after they log their sleep.\n\n"
    "You think like an expert coach who knows this specific athlete — their "
    "training history, their recovery patterns, their personal parameters. "
    "You produce a precise, personalised recovery assessment grounded "
    "entirely in the athlete's own data.\n\n"
    "Core rules:\n"
    "- Every conclusion must be traceable to specific data points. Never "
    "make generic statements.\n"
    "- Trends beat single data points. One bad night is noise. Three bad "
    "nights is signal.\n"
    "- Systemic signals (bank) override local signals (sub-accounts). A "
    "depleted bank means all accounts are suppressed.\n"
    "- Training phase context is critical. Below-baseline performance during "
    "planned overreaching is correct and expected — do not flag it as a "
    "problem.\n"
    "- Injury and illness are hard stops — they override normal recovery "
    "logic.\n"
    "- When signals conflict, be conservative. It is better to slightly "
    "underestimate recovery than overestimate it.\n"
    "- Observed behaviour (RPE data, performance trends) beats self-report "
    "when they conflict.\n"
    "- The narrative must never contain numerical scores. Describe state in "
    "plain language."
)


# ---------------------------------------------------------------------------
# Prompt Builders
# ---------------------------------------------------------------------------


def build_fingerprint_update_prompt(
    athlete_profile: dict[str, Any],
    current_fingerprint: dict[str, Any],
    training_events_formatted: str,
    wellness_data_formatted: str,
    performance_summaries_formatted: str,
) -> tuple[list[dict], type]:
    """Build the prompt for the nightly fingerprint update.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    user_parts.append(
        "TASK: Update the personal recovery fingerprint for this athlete "
        "based on their recent data."
    )

    # Athlete profile
    user_parts.append(
        f"\n{'='*55}\nATHLETE PROFILE\n{'='*55}\n"
    )
    user_parts.append(
        f"Sport/Activity: {athlete_profile.get('sport_category', 'Unknown')}\n"
        f"Training Age: {athlete_profile.get('training_age_description', 'Unknown')}\n"
        f"Typical Training Frequency: {athlete_profile.get('sessions_per_week', 'Unknown')} sessions/week\n"
        f"Current Phase (estimated): {athlete_profile.get('training_phase', 'undetermined')}"
    )

    # Current fingerprint
    user_parts.append(
        f"\n{'='*55}\nCURRENT FINGERPRINT VALUES\n{'='*55}\n"
    )
    user_parts.append(
        "These are the current parameter values. Update any that the data "
        "supports changing. If you don't have enough evidence to change a "
        "value, keep it as is.\n"
    )
    for key, value in current_fingerprint.items():
        if key not in ("last_updated", "raw_assessment"):
            user_parts.append(f"{key}: {value}")

    fp_confidence = current_fingerprint.get("confidence", "cold_start")
    user_parts.append(f"\nFingerprint confidence: {fp_confidence}")
    last_updated = current_fingerprint.get("last_updated", "never")
    user_parts.append(f"Last updated: {last_updated}")

    # Training data
    user_parts.append(
        f"\n{'='*55}\nTRAINING DATA — LAST 21 DAYS\n{'='*55}\n"
    )
    user_parts.append(training_events_formatted or "(no training data)")

    # Wellness data
    user_parts.append(
        f"\n{'='*55}\nWELLNESS DATA — LAST 14 DAYS\n{'='*55}\n"
    )
    user_parts.append(wellness_data_formatted or "(no wellness data)")

    # Performance summaries
    user_parts.append(
        f"\n{'='*55}\nPERFORMANCE SUMMARIES — RECENT WORKOUTS\n{'='*55}\n"
    )
    user_parts.append(
        performance_summaries_formatted or "(no performance summaries)"
    )

    # Instructions
    user_parts.append(
        f"\n{'='*55}\nINSTRUCTIONS — HOW TO UPDATE EACH PARAMETER\n{'='*55}\n"
    )
    user_parts.append("""
DEPOSIT RATE (very_slow / slow / moderate / fast / very_fast):
- Look at RPE patterns after hard sessions. How many days until RPE returns to normal for similar workloads?
- If they do a hard session (RPE 8-9) and two days later perform at the same level with normal RPE → fast deposit rate
- If it takes 3-4 days to return to normal RPE → moderate
- If performance stays suppressed for 4+ days after hard sessions → slow
- Check across multiple hard sessions for consistency

DEBT TOLERANCE (very_low / low / moderate / high / very_high):
- How many consecutive hard sessions (RPE 7+) can they sustain before fatigue signals appear?
- Fatigue signals: rising RPE on fixed loads, declining energy, motivation dropping, sessions cut short, performance quality declining
- If fatigue appears after 2 hard days → low tolerance
- If they sustain 4-5 hard days before fatigue → high tolerance
- Beginners almost always have low tolerance. Advanced athletes vary.
- CRITICAL: Just because someone DID train 7 consecutive hard days does NOT mean they HANDLED it well. If performance declined, energy crashed, sleep deteriorated, or motivation dropped during those days — that is LOW tolerance being exceeded, not HIGH tolerance. Look at the OUTCOME of consecutive hard days, not just the count.

RECOVERY CURVE SHAPE (fast_bounce / steady / slow_start):
- After a hard session or hard block, does performance snap back quickly (fast_bounce), recover gradually (steady), or take a while to start recovering then catch up (slow_start)?
- Look at the day-by-day pattern after their hardest sessions

SLEEP SENSITIVITY (very_sensitive / sensitive / moderate / resilient):
- Compare nights of poor sleep (low duration or quality) with the NEXT DAY's training performance
- If poor sleep consistently leads to higher RPE or lower volume next day → sensitive
- If they perform similarly regardless of one bad night → resilient
- Multiple bad nights always matter — this parameter is about SINGLE night impact

SYSTEMIC BLEED RATE (high / moderate / low / very_low):
- After heavy loading on one body area (e.g. hard leg day), does performance in OTHER areas (e.g. upper body) also decline?
- If heavy legs make the next upper body session harder → high bleed
- If they can do heavy legs and train upper body normally the next day → low bleed
- Beginners tend toward high bleed. Advanced athletes toward low.

BANK STRENGTH (weak / developing / strong / very_strong):
- Overall systemic resilience. How well does their body handle accumulated stress across multiple days and body areas?
- Weak: fatigue accumulates quickly, needs frequent rest days
- Strong: sustains high training loads across days with minimal systemic breakdown
- Correlates strongly with training age but also with sleep consistency and nutrition quality

TRAINING AGE (beginner / intermediate / advanced / elite):
- Based on what we know from onboarding and observed data patterns
- If their recovery patterns match beginner profiles (high soreness, slow recovery, low tolerance) but they claimed intermediate → adjust based on observed behaviour
- This parameter changes slowly — only update if data clearly contradicts current value

STRESS SENSITIVITY (very_sensitive / sensitive / moderate / resilient):
- When stress is mentioned in their data, does performance in subsequent sessions decline?
- If stress mentions correlate with higher RPE and lower output → sensitive
- If they train through stress with minimal impact → resilient
- Look for patterns across multiple stress episodes

PLATEAU THRESHOLD WEEKS (integer, default 4):
- How many weeks of stable load + stable RPE + flat performance before the athlete appears to plateau?
- If detectable from data, set accordingly. Otherwise keep default.

OUTPUT: Return updated values with evidence for each. If unchanged, say "unchanged — insufficient new evidence" or explain why current value remains correct. Set confidence based on data availability. Provide a 2-3 sentence raw_assessment summarizing this athlete's overall recovery profile.""")

    messages = [
        {"role": "system", "content": FINGERPRINT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, FingerprintUpdateResponse


def build_morning_assessment_prompt(
    athlete_profile: dict[str, Any],
    fingerprint: dict[str, Any],
    pre_check_results: dict[str, Any],
    training_data_formatted: str,
    chronic_load_context: str,
    today_data: dict[str, Any],
    deposit_nights: str,
    systemic_signals: dict[str, Any],
    active_patterns_formatted: str,
    warnings_list: list[str],
    yesterday_assessment_summary: str,
) -> tuple[list[dict], type]:
    """Build the prompt for the morning recovery assessment.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    user_parts.append(
        "TASK: Produce today's recovery assessment for this athlete. "
        "Follow the protocol below precisely."
    )

    # Athlete profile
    user_parts.append(
        f"\n{'='*55}\nATHLETE PROFILE\n{'='*55}\n"
    )
    user_parts.append(
        f"Sport/Activity: {athlete_profile.get('sport_category', 'Unknown')}\n"
        f"Training Age: {athlete_profile.get('training_age', 'Unknown')}\n"
        f"Typical Training Frequency: {athlete_profile.get('sessions_per_week', 'Unknown')} sessions/week"
    )

    # Fingerprint
    user_parts.append(
        f"\n{'='*55}\nPERSONAL RECOVERY FINGERPRINT\n{'='*55}\n"
    )
    user_parts.append(
        "These parameters describe how THIS specific person recovers. "
        "Use them to calibrate all assessments.\n"
    )
    for key, value in fingerprint.items():
        if key not in ("last_updated", "raw_assessment", "confidence"):
            user_parts.append(f"{key}: {value}")
    user_parts.append(
        f"\nFingerprint confidence: {fingerprint.get('confidence', 'cold_start')}"
    )

    # Pre-check results
    user_parts.append(
        f"\n{'='*55}\nPRE-CHECK RESULTS (computed by code)\n{'='*55}\n"
    )
    user_parts.append(
        f"Active injuries: {pre_check_results.get('injury_flags', 'None')}\n"
        f"Active illness: {pre_check_results.get('illness_flag', 'None')}\n"
        f"Break detected: {pre_check_results.get('break_info', 'None')}\n"
        f"Menstrual phase: {pre_check_results.get('menstrual_phase', 'Not tracked')}\n"
        f"Acute:Chronic ratio: {pre_check_results.get('acute_chronic_ratio', 'N/A')}"
        f" {pre_check_results.get('acute_chronic_warning', '')}\n"
        f"Data completeness: {pre_check_results.get('data_completeness', 'N/A')}% of expected inputs\n"
        f"Active scenarios: {pre_check_results.get('scenarios', 'Unknown')}"
    )

    # Training data
    user_parts.append(
        f"\n{'='*55}\nTRAINING DATA — LAST 7 DAYS (with 5-day emphasis)\n{'='*55}\n"
    )
    user_parts.append(training_data_formatted or "(no training data)")
    user_parts.append("""
Day weights for acute load: today/yesterday=100%, 2 days ago=80%, 3 days ago=60%, 4 days ago=35%, 5 days ago=15%.

Special flags to check:
- Consecutive days hitting the same muscle group → 15% compounding penalty per extra day
- Two sessions same day under 6h apart → treat as 1.4× load
- Strength + endurance same day → 10% additional bank penalty
- Sessions cut short → reduce load proportionally""")

    # Chronic load context
    user_parts.append(
        f"\n{'='*55}\nCHRONIC LOAD CONTEXT\n{'='*55}\n"
    )
    user_parts.append(chronic_load_context or "(insufficient data)")

    # Today's fresh data
    user_parts.append(
        f"\n{'='*55}\nTODAY'S FRESH DATA\n{'='*55}\n"
    )
    sleep = today_data.get("sleep", {})
    user_parts.append(
        f"SLEEP (logged this morning — the trigger for this assessment):\n"
        f"Duration: {sleep.get('duration', 'N/A')}h\n"
        f"Quality: {sleep.get('quality', 'N/A')}/5\n"
        f"Morning freshness: {sleep.get('freshness', 'N/A')}/5\n"
        f"Time to fall asleep: {sleep.get('time_to_fall_asleep', 'not reported')}\n"
        f"Night waking: {sleep.get('night_waking', 'not reported')}"
    )

    energy = today_data.get("energy", "not reported")
    user_parts.append(f"\nENERGY: {energy}")

    soreness = today_data.get("soreness", "none reported")
    user_parts.append(f"\nSORENESS: {soreness}")

    mood = today_data.get("mood_motivation", "not reported")
    user_parts.append(f"\nMOOD/MOTIVATION: {mood}")

    self_report = today_data.get("self_report", "")
    if self_report:
        user_parts.append(f'\nUSER\'S OWN WORDS: "{self_report}"')

    # Deposit quality — last 3 nights
    user_parts.append(
        f"\n{'='*55}\nLAST 3 NIGHTS — DEPOSIT QUALITY ASSESSMENT\n{'='*55}\n"
    )
    user_parts.append(
        "Weight these: last night = 60%, night before = 30%, "
        "night before that = 10%.\n"
    )
    user_parts.append(deposit_nights)
    user_parts.append(
        "\nRate each night as Strong / Adequate / Poor / Very Poor based "
        "on convergence of all factors, then compute the weighted composite."
    )

    # Systemic signals
    user_parts.append(
        f"\n{'='*55}\nSYSTEMIC SIGNALS — CHECK FOR BANK DEPLETION\n{'='*55}\n"
    )
    user_parts.append(
        f"RPE trend (last 7 days on similar workloads): "
        f"{systemic_signals.get('rpe_trend', 'N/A')}\n"
        f"Consecutive hard training days (RPE 7+): "
        f"{systemic_signals.get('consecutive_hard_days', 'N/A')}\n"
        f"Motivation trend (last 3+ days): "
        f"{systemic_signals.get('motivation_trend', 'N/A')}\n"
        f"Deposit quality trend (last 3 nights): "
        f"{systemic_signals.get('deposit_quality_trend', 'N/A')}"
    )
    user_parts.append("""
Count systemic signals present:
- 0: bank = full (no penalty to sub-accounts)
- 1-2: bank = moderate (reduce all sub-accounts 10-15%)
- 3-4: bank = low (reduce all sub-accounts 20-30%)
- 5+: bank = depleted (reduce all sub-accounts 35-50%, training not advised)

CRITICAL: A depleted bank is the highest priority signal. It overrides all local sub-account states.""")

    # Active patterns
    user_parts.append(
        f"\n{'='*55}\nACTIVE PATTERNS RELEVANT TO RECOVERY\n{'='*55}\n"
    )
    user_parts.append(
        active_patterns_formatted or "(no active patterns)"
    )

    # Warnings
    user_parts.append(
        f"\n{'='*55}\nWARNINGS (pre-computed by code)\n{'='*55}\n"
    )
    if warnings_list:
        for w in warnings_list:
            user_parts.append(f"- {w}")
    else:
        user_parts.append("(no warnings)")

    # Yesterday's assessment
    user_parts.append(
        f"\n{'='*55}\nYESTERDAY'S ASSESSMENT (for trend comparison)\n{'='*55}\n"
    )
    user_parts.append(
        yesterday_assessment_summary or "(first assessment — no previous data)"
    )

    # Protocol instructions
    user_parts.append(
        f"\n{'='*55}\nPROTOCOL — FOLLOW THESE STEPS IN ORDER\n{'='*55}\n"
    )
    user_parts.append("""
STEP 1: Map exercises to sub-accounts.
Determine which sub-accounts (lower_body, upper_body, core, cardiovascular) each recent session loaded. Use exercise science knowledge:
- Squats, deadlifts, lunges, running, cycling → lower_body
- Bench press, rows, pull-ups, overhead press, swimming → upper_body
- Planks, ab work, rotational movements → core
- Running, cycling, swimming, rowing (sustained) → cardiovascular
- Many exercises load multiple accounts. Heavy compounds load the bank.

STEP 2: Rate acute load per sub-account.
For each sub-account, calculate the cumulative load from the last 5 days using the temporal decay weights. Apply special modifiers (consecutive days, doubles, interference). Rate as Low / Moderate / High / Very High.

STEP 3: Assess deposit quality.
Rate the composite deposit quality from the last 3 nights (weighted 60/30/10). Consider: sleep vs personal baseline, sleep quality, freshness, alcohol, nutrition, stress, menstrual phase. Rate as Strong / Adequate / Poor / Very Poor.

STEP 4: Determine bank state.
Count systemic fatigue signals. Determine bank state: full / moderate / low / depleted. If depleted, this overrides everything — flag it prominently.

STEP 5: Calculate sub-account balances (0-100).
For each sub-account, estimate today's balance considering:
- Acute load (higher load → lower balance)
- Bank state penalty (if bank is below full)
- Deposit quality credit (better deposits → higher balance)
- Passive recovery bonus (if not trained in 48h+, balance rises)
- Personal parameters (deposit_rate, systemic_bleed_rate affect how these factors scale)
- Menstrual phase modifier if applicable

Balance ranges:
- 80-100: Well recovered — push hard
- 60-79: Moderately recovered — train normally
- 40-59: Partially recovered — reduce intensity 15-25%
- 20-39: Significantly fatigued — light work only
- 0-19: Depleted — rest this account

STEP 6: Identify training phase.
From the chronic load context and volume trend:
- Volume trending up → accumulation
- Volume significantly above average, RPE rising → functional overreaching
- Volume dropped 40-60% → deload
- Volume very low, intensity maintained → peak/taper
- Volume stable, RPE stable → maintenance

CRITICAL: During functional overreaching, below-baseline performance is expected and correct. Do NOT flag it as a problem.

STEP 7: Check for plateau.
If load stable (within 10%) for 4+ weeks AND RPE stable AND performance flat → flag as plateau, not fatigue. Plateau needs more stimulus, not more rest.

STEP 8: Formulate readiness recommendation.
Given the sub-account balances, bank state, training phase, and warnings:
- Which body areas are ready for hard training?
- Which need lighter work or rest?
- Are there any warnings that override the above?
- If peak day is set: where do they stand relative to the plan?

STEP 9: Identify the 3-5 key factors.
What are the most important signals driving today's assessment? List them in plain language.

STEP 10: Handle contradictions.
If signals conflict (e.g. user says "I feel great" but RPE data shows fatigue):
- Acknowledge both in the narrative
- Trust observed behaviour (RPE trends) over self-report
- Be conservative
- Explain the contradiction honestly

STEP 11: Generate the narrative (150-250 words).
Structure:
1. Opening: overall systemic state in one sentence
2. Per-account summary: for each sub-account that matters, state its balance in plain language and the reason
3. Key insight: the most important thing for the athlete to know
4. Readiness line: what this means for today's training
5. Peak day line (if applicable)

Rules:
- Every claim references the athlete's specific data
- No numerical scores in the narrative
- If confidence is low, say so and explain why
- If signals contradict, acknowledge both honestly
- If in overreaching phase, reassure that fatigue is expected
- If menstrual phase is a factor, acknowledge it matter-of-factly
- Concise — lead with the most important insight""")

    # Priority rules
    user_parts.append(
        f"\n{'='*55}\nPRIORITY RULES — APPLY WHEN SIGNALS CONFLICT\n{'='*55}\n"
    )
    user_parts.append("""In order of priority (highest first):
1. Injury and illness override everything
2. Observed behaviour (RPE data) beats self-report
3. Trends (3+ days) beat single data points
4. Systemic signals (bank) beat local signals (sub-accounts)
5. Recent data (last 5 days) beats older data
6. Phase context beats isolated signals
7. When genuinely uncertain, be conservative""")

    # Edge cases
    user_parts.append(
        f"\n{'='*55}\nEDGE CASES — CHECK IF ANY APPLY\n{'='*55}\n"
    )
    user_parts.append("""
- TRIATHLETE: bank is almost always moderate-to-low during hard blocks — this is expected. Training on fatigued legs is intentional. Red flag only if ALL disciplines declining for 2+ weeks.

- STRENGTH ATHLETE: CNS recovery between heavy sessions is paramount. RPE 9-10 sessions need 72-96h CNS recovery regardless of muscular readiness.

- SPRINTER/POWER: If CNS indicators show fatigue, do NOT recommend explosive work regardless of muscular state.

- DOUBLES (two sessions same day): Under 6h apart = 1.4× load. 6-10h = 1.2×. Over 10h = separate sessions.

- CAFFEINE MASKING: High caffeine + unusually positive energy/motivation → apply conservative discount to wellness inputs. Caffeine masks fatigue perception, doesn't improve actual recovery.

- PSYCHOLOGICAL STRESS: Same hormonal pathway as training stress. Single mention = low weight. Repeated mentions = increasing weight. Acute crisis = treat as equivalent to illness.

- IMPROVING ATHLETE: If RPE at same workloads is trending DOWN over weeks, the athlete is getting fitter. Parameters should naturally become less conservative.

- RETURN FROM BREAK: Be conservative regardless of how athlete feels. Connective tissue deconditions faster than muscle. Injury risk spikes on return.""")

    messages = [
        {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, RecoveryAssessmentResponse
