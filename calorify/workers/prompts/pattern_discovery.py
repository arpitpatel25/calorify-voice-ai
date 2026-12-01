"""
Prompt templates and structured-output response models for the Pattern
Discovery Worker.

Lives in ``workers/prompts/`` — one file per worker/feature so prompts
stay organised as the project grows.  Each function accepts pre-formatted
data strings and returns a ready-to-send ``messages`` list (system + user).

The Pydantic ``*Response`` models define the contract between the LLM and
our pipeline.  They are passed to ``llm.complete_structured()`` so the API
guarantees the response conforms to the schema.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


# ===================================================================
# Structured-output response models — Pattern Analysis (Step 2)
# ===================================================================


class SimpleDirectDataResponse(BaseModel):
    """LLM response shape for simple_direct pattern data."""

    trigger_module: str
    trigger_condition: str
    outcome_module: str
    expected_outcome: str
    typical_delay: str  # "same_night" | "next_day" | "2_days"
    strength: str  # "strong" | "moderate" | "weak"


class SequenceStepResponse(BaseModel):
    """One step in a multi-day sequence."""

    day: int
    module: str
    expected_event: str
    is_trigger: bool = False


class MultiDaySequenceDataResponse(BaseModel):
    """LLM response shape for multi_day_sequence pattern data."""

    sequence_steps: list[SequenceStepResponse] = Field(default_factory=list)
    total_days: int = 0
    critical_break_points: list[int] = Field(default_factory=list)
    cascade_probability: float = 0.0


class CycleDayRangeResponse(BaseModel):
    """Start/end cycle days."""

    start: int = 0
    end: int = 0


class CyclicalDataResponse(BaseModel):
    """LLM response shape for cyclical pattern data."""

    cycle_type: str  # "menstrual" | "weekly" | "seasonal" | "monthly"
    phase_or_period: str
    expected_pattern: str
    cycle_day_range: CycleDayRangeResponse = Field(
        default_factory=CycleDayRangeResponse
    )
    recurrence_rate: float = 0.0


class LongTermTrendDataResponse(BaseModel):
    """LLM response shape for long_term_trend pattern data."""

    metric: str
    module: str
    direction: str  # "increasing" | "decreasing" | "fluctuating"
    rate_of_change: str  # "gradual" | "moderate" | "rapid"
    time_window_days: int = 0
    start_value: float = 0.0
    current_value: float = 0.0
    target_value: Optional[float] = None


class SupportingEvidenceResponse(BaseModel):
    """One piece of evidence supporting a discovered pattern."""

    date: str  # ISO date string e.g. "2026-02-23"
    description: str
    event_ids: list[str] = Field(default_factory=list)


class WhenToSurfaceResponse(BaseModel):
    """Surfacing rules for a pattern."""

    timing: str  # "trigger_detected" | "outcome_window" | "pattern_active" | "check_in"
    channel: str  # "voice_call" | "notification" | "both"
    frequency: str  # "every_occurrence" | "once_per_pattern" | "daily_max_once"
    minimum_confidence: str  # "observing" | "emerging" | "confirmed"


class DiscoveredPatternResponse(BaseModel):
    """A single pattern discovered by the LLM."""

    pattern_type: str  # "simple_direct" | "multi_day_sequence" | "cyclical" | "long_term_trend"
    pattern_name: str
    pattern_description: str
    modules_involved: list[str] = Field(default_factory=list)

    # Type-specific data — only one populated, matching pattern_type
    simple_direct_data: Optional[SimpleDirectDataResponse] = None
    multi_day_sequence_data: Optional[MultiDaySequenceDataResponse] = None
    cyclical_data: Optional[CyclicalDataResponse] = None
    long_term_trend_data: Optional[LongTermTrendDataResponse] = None

    # Supporting evidence
    supporting_evidence: list[SupportingEvidenceResponse] = Field(
        default_factory=list
    )

    # Guidance texts
    warning_text: Optional[str] = None
    suggestion_text: Optional[str] = None
    encouragement_text: Optional[str] = None
    insight_text: Optional[str] = None

    # Classification
    intervention_type: str  # "warning" | "suggestion" | "encouragement" | "insight"
    impact_level: str  # "high" | "medium" | "low"
    actionability: str  # "highly_actionable" | "moderately_actionable" | "awareness_only"
    when_to_surface: WhenToSurfaceResponse
    estimated_confidence: str  # "observing" | "emerging" | "confirmed"
    occurrences_found: int


class PatternDiscoveryResponse(BaseModel):
    """Top-level LLM response for pattern discovery (Step 2)."""

    discovered_patterns: list[DiscoveredPatternResponse] = Field(
        default_factory=list
    )


# ===================================================================
# Structured-output response model — Deduplication (Step 3)
# ===================================================================


class DedupResponse(BaseModel):
    """LLM response for deduplication similarity check (Step 3)."""

    is_duplicate: bool
    most_similar_pattern_id: Optional[str] = None
    reasoning: str


# ===================================================================
# System messages
# ===================================================================

PATTERN_DISCOVERY_SYSTEM = (
    "You are a sports-science and behavioral-analytics engine embedded in "
    "CalorifyAI, a health and fitness coaching app used by serious athletes, "
    "competitive gym-goers, and health-conscious individuals. "
    "Your job is to discover meaningful behavioral patterns from tracked "
    "event data. You must be rigorous, evidence-based, and never speculate "
    "beyond what the data shows. Always respond with valid JSON."
)

PATTERN_DEDUP_SYSTEM = (
    "You are a pattern deduplication engine. "
    "Always respond with valid JSON."
)


# ===================================================================
# Step 2 — Pattern Analysis prompt
# ===================================================================


def build_pattern_analysis_messages(
    *,
    user_profile: str,
    user_goals: str,
    formatted_events: str,
    formatted_memories: str,
    formatted_existing: str,
) -> list[dict[str, str]]:
    """Build the LLM messages for Step 2: Pattern Analysis.

    Returns a ``[system, user]`` message list ready for
    ``llm.complete_structured()``.

    Prompt specification: ``11_FLOW_PATTERN_DISCOVERY.md`` — Step 2.
    """
    prompt = f"""Analyze the following 8 days of health and fitness event data for a user and discover behavioral patterns.

USER PROFILE:
{user_profile}

USER GOALS:
{user_goals}

EVENT DATA (LAST 8 DAYS):
{formatted_events}

MODULE MEMORY SUMMARIES:
{formatted_memories}

EXISTING PATTERNS (to avoid duplicates):
{formatted_existing if formatted_existing else "None discovered yet."}

---

WHAT IS A PATTERN?

A pattern is a repeating, data-proven relationship between behaviors and outcomes across the user's tracked modules. Patterns can be:
- NEGATIVE: a behavior that leads to a worse outcome (e.g. late eating → poor sleep)
- POSITIVE: a behavior that leads to a better outcome (e.g. consistent pre-workout meal → higher training output)
- NEUTRAL/INSIGHT: a recurring tendency worth surfacing (e.g. calorie intake drops on rest days)

Both positive and negative patterns are equally important. Positive patterns reinforce what the user is doing right. Negative patterns highlight what can be improved.

---

CRITICAL RULES — READ CAREFULLY:

1. EVIDENCE ONLY: Every pattern you report MUST be directly supported by specific data points present in the EVENT DATA above. If the data does not contain explicit evidence for a relationship, do NOT report it — no matter how plausible it seems from general knowledge. Do NOT infer behaviors that are not tracked (e.g. do not assume screen time, hydration, or stress unless those events exist in the data).

2. MINIMUM OCCURRENCES:
   - simple_direct: the A→B relationship must appear on at least 2 separate occasions in the data
   - multi_day_sequence: the full or partial cascade must appear on at least 2 separate occasions
   - cyclical: at least 2 complete cycles must be visible
   - long_term_trend: at least 3 weeks of directional data (unlikely with 8 days — only report if clearly visible)

3. NO DUPLICATES: Do not re-discover patterns already listed in EXISTING PATTERNS.

4. GOAL-RELEVANT: Prioritize patterns that are relevant to the user's stated goals. A pattern affecting a goal the user cares about is more important than one they don't.

5. BOTH DIRECTIONS: Actively look for positive patterns (behaviors leading to good outcomes) as well as negative patterns. Examples of positive patterns:
   - Consistent pre-workout nutrition timing → higher training performance
   - Early dinner habit → consistently good sleep quality
   - Regular supplement adherence → stable energy levels
   - Rest day placement after heavy training → better recovery scores

6. ACTIONABLE: The pattern should describe something the user can act on or should be aware of. Avoid trivially obvious observations (e.g. "user eats breakfast every day" is not a pattern unless it correlates with a measurable outcome).

7. CROSS-MODULE: The most valuable patterns connect behaviors across different modules (e.g. nutrition → sleep, training → energy, menstrual_cycle → training performance). Single-module observations are valid only if they reveal a non-obvious trend.

8. USER CONTEXT: Consider the user's fitness level, goals, training style, and any health conditions from the profile. A pattern relevant to a competitive athlete (e.g. periodization effects) differs from one relevant to someone focused on weight loss.

---

AVAILABLE MODULES (for modules_involved field):
nutrition, supplements, caffeine, alcohol, training, competition, sleep, recovery_checkin, recovery_action, energy, mental_state, menstrual_cycle, illness, injury, contextual, hunger_satiety, body_composition

---

PATTERN TYPES:

1. simple_direct: A→B causation between two modules
   Negative examples: late meals → poor sleep, alcohol → low energy next day, skipping meals → evening binge
   Positive examples: high-protein dinner → better sleep quality, morning caffeine before 10am → sustained energy, consistent bedtime → higher training output

2. multi_day_sequence: A→B→C→D cascade across multiple days
   Negative examples: alcohol + late dinner → poor sleep → low energy → skipped training → guilt → overeating
   Positive examples: good sleep → high energy → strong training session → better mood → disciplined nutrition

3. cyclical: Recurring patterns tied to cycles (menstrual, weekly, seasonal)
   Examples: luteal phase → reduced strength/endurance, weekday vs weekend nutrition adherence, Monday high motivation pattern, follicular phase → peak performance window

4. long_term_trend: Gradual shifts over weeks
   Examples: progressive overload trend, protein intake increasing, sleep duration declining, training frequency dropping

---

GUIDANCE TEXT RULES:

For each pattern, generate the appropriate guidance text based on intervention_type:
- "warning": Set warning_text — alert about a negative pattern that could hurt their goals. Be specific and cite what the data shows.
- "suggestion": Set suggestion_text — actionable advice to improve or change a negative behavior. Be concrete (e.g. "Try finishing dinner before 8:30 PM" not "Eat earlier").
- "encouragement": Set encouragement_text — reinforce a positive pattern. Acknowledge what they're doing well and why it matters for their goals.
- "insight": Set insight_text — surface a neutral observation that adds self-awareness. No judgment, just data.

Set the non-applicable text fields to null. A pattern should have exactly ONE primary intervention_type, though you may optionally populate a secondary text field if appropriate (e.g. a "warning" pattern can also have a suggestion_text for what to do instead).

---

FIELD VALUE CONSTRAINTS:

- pattern_type: "simple_direct" | "multi_day_sequence" | "cyclical" | "long_term_trend"
- simple_direct_data.typical_delay: "same_night" | "next_day" | "2_days"
- simple_direct_data.strength: "strong" | "moderate" | "weak"
- cyclical_data.cycle_type: "menstrual" | "weekly" | "seasonal" | "monthly"
- long_term_trend_data.direction: "increasing" | "decreasing" | "fluctuating"
- long_term_trend_data.rate_of_change: "gradual" | "moderate" | "rapid"
- intervention_type: "warning" | "suggestion" | "encouragement" | "insight"
- impact_level: "high" | "medium" | "low"
- actionability: "highly_actionable" | "moderately_actionable" | "awareness_only"
- when_to_surface.timing: "trigger_detected" | "outcome_window" | "pattern_active" | "check_in"
- when_to_surface.channel: "voice_call" | "notification" | "both"
- when_to_surface.frequency: "every_occurrence" | "once_per_pattern" | "daily_max_once"
- when_to_surface.minimum_confidence: "observing" | "emerging" | "confirmed"
- estimated_confidence: "observing" | "emerging" | "confirmed"
- supporting_evidence.date: single ISO date string (e.g. "2026-02-23"), NEVER a date range
- cascade_probability / recurrence_rate: float between 0.0 and 1.0
- critical_break_points: array of integers (day numbers in the sequence)

If no patterns are found, return {{"discovered_patterns": []}}."""

    return [
        {"role": "system", "content": PATTERN_DISCOVERY_SYSTEM},
        {"role": "user", "content": prompt},
    ]


# ===================================================================
# Step 3 — Deduplication Similarity Check prompt
# ===================================================================


def build_dedup_similarity_messages(
    *,
    discovered_pattern_json: str,
    formatted_existing_patterns: str,
) -> list[dict[str, str]]:
    """Build the LLM messages for Step 3: Deduplication similarity check.

    Returns a ``[system, user]`` message list ready for
    ``llm.complete_structured()``.

    Prompt specification: ``11_FLOW_PATTERN_DISCOVERY.md`` — Step 3.
    """
    prompt = f"""Compare this newly discovered pattern with existing patterns and determine if it's a duplicate.

NEW PATTERN:
{discovered_pattern_json}

EXISTING PATTERNS (same type and overlapping modules):
{formatted_existing_patterns}

A pattern is a duplicate if it describes essentially the same behavioral relationship,
even if the wording is slightly different.

Return is_duplicate as true only if the new pattern is essentially the same as an existing one.
If it covers a different aspect or direction of the relationship, it is NOT a duplicate."""

    return [
        {"role": "system", "content": PATTERN_DEDUP_SYSTEM},
        {"role": "user", "content": prompt},
    ]
