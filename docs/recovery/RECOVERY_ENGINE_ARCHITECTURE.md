# Recovery Engine — Architecture & Flow

> **What this file is:** The complete technical flow for the recovery engine — what runs when, what data is fetched, what the LLM does, and how the output is stored. This is the implementation blueprint.
>
> **Related docs:**
> - RECOVERY_FRAMEWORK.md — the mental model
> - RECOVERY_RUNBOOK.md — the 12-step reasoning protocol (what the LLM follows)
> - RECOVERY_IMPLEMENTATION_DECISIONS.md — all implementation decisions
> - RECOVERY_SCHEMAS.md — the two new collection schemas
> - RECOVERY_ONBOARDING.md — onboarding flow

---

## Overview

The recovery engine has two stages that run at different times:

| Stage | When | Trigger | What It Does |
|---|---|---|---|
| **Nightly Pre-computation** | Every night (nightly worker) | Cron job | Gathers data, computes metrics, updates fingerprint, stores pre-computed context |
| **Morning Assessment** | After sleep is logged | SleepEvent creation | Takes pre-computed context + today's data, one LLM call, produces daily assessment |

The nightly job does the heavy lifting. The morning trigger is a lighter operation that adds today's fresh data and produces the final output.

---

## Stage 1: Nightly Pre-computation

Runs as Job 3 in the nightly worker, after Memory Refresh (Job 1) and Pattern Lifecycle (Job 2). Runs for every user who has completed recovery onboarding.

### Step-by-step flow

```
1. FETCH RecoveryEngineBaseline document for this user
   - Collection: RecoveryEngineBaseline
   - If document doesn't exist → skip (onboarding not complete)
   - If onboarding_complete is false → skip

2. FETCH all training events from last 21 days
   - Collection: TrainingEvent
   - Fields needed: exercises (names, sets, reps, weight), RPE,
     duration_minutes, training_type, performance_quality, feel,
     strength_data, cardio_data, event_date, timestamp
   - Sort by event_date descending

3. FETCH all sleep events from last 7 days
   - Collection: SleepEvent
   - Fields needed: duration_hours, sleep_quality, bedtime, wake_time,
     disruptions, time_to_fall_asleep_minutes, event_date

4. FETCH all recovery check-ins from last 7 days
   - Collection: RecoveryCheckin
   - Fields needed: overall_soreness, overall_fatigue,
     readiness_to_train, soreness_areas (body_part + severity + type),
     event_date

5. FETCH all energy events from last 7 days
   - Collection: EnergyEvent
   - Fields needed: energy_level, trend, time_of_day, event_date

6. FETCH nutrition events from last 7 days
   - Collection: CalorieEvent
   - Fields needed: total_calories, total_protein_g, meal_type,
     meal_time, event_date

7. FETCH context/stress data from last 7 days
   - Collections: MentalStateEvent, ContextualEvent, IllnessEvent,
     InjuryEvent, CaffeineEvent, AlcoholEvent, MenstrualCycleEvent
   - Fields needed (per collection):
     - MentalStateEvent: stress_level, mood, motivation_level
     - ContextualEvent: context_type, severity_impact
     - IllnessEvent: illness_type, status, severity
     - InjuryEvent: body_part, status, pain_level, affected_exercises
     - CaffeineEvent: source, time_consumed, caffeine_mg
     - AlcoholEvent: total_standard_drinks, next_day_effects
     - MenstrualCycleEvent: cycle_phase, event_type

8. FETCH recent performance summaries from last 21 days
   - Collection: Conversation
   - Filter: mode = "workout" AND performance_summary exists
   - Fields needed: performance_summary, started_at, workout_state_text

9. RUN PRE-CHECKS (pure code, no LLM):

   9a. Injury check
       - Scan InjuryEvent from last 7 days
       - If any with status in ["new", "active", "recovering"]:
         → Flag affected body_part as structurally compromised
         → Record pain_level and affected_exercises

   9b. Illness check
       - Scan IllnessEvent from last 7 days
       - If any with status in ["onset", "active"]:
         → Flag illness active with severity
         → This will reduce all account balances in the LLM assessment

   9c. Break detection
       - Scan training events for gaps of 7+ consecutive days
       - If gap found:
         → Flag break_detected = true
         → Calculate gap duration
         → Load training_age from fingerprint to estimate detraining impact

   9d. Menstrual phase calculation
       - If user tracks menstrual cycle:
         → Find most recent MenstrualCycleEvent with event_type = "period_start"
         → Calculate days since last period
         → Determine phase: follicular (1-13), ovulation (13-15),
           luteal (15-26), menstrual (26-28+)
         → Record phase and approximate modifier

10. COMPUTE acute:chronic ratio (pure code):
    - Acute load = total training volume from last 7 days
    - Chronic load = average weekly training volume over last 6 weeks
      (from 21 days of data, extrapolated)
    - Ratio = acute / chronic
    - Flag if ratio > 1.3 (injury risk)
    - Flag if ratio > 1.5 (high injury risk)

11. COMPUTE data completeness score (pure code):
    - Expected inputs: sleep (7 days), training events, energy (7 days),
      nutrition (7 days), at least some wellness data
    - Score = count of available inputs / count of expected inputs
    - 0.0 to 1.0

12. UPDATE fingerprint (LLM call, runs every night):
    - Build prompt with:
      → All 21 days of training data (exercises, volume, RPE)
      → All 7 days of sleep data
      → All 7 days of wellness data (energy, soreness, fatigue)
      → Recent performance summaries
      → Current fingerprint parameter values
      → User's training age and sport category
    - Ask LLM to assess and update each parameter:
      → deposit_rate: based on RPE recovery patterns after hard sessions
      → debt_tolerance: based on how many hard days before fatigue flags
      → recovery_curve_shape: fast bounce vs slow steady
      → sleep_sensitivity: correlation between poor sleep and next-day RPE
      → systemic_bleed_rate: cross-account fatigue patterns
      → bank_strength: overall systemic resilience
      → stress_sensitivity: correlation between stress and performance
      → plateau_threshold_weeks: if detectable from data
    - LLM returns: updated fingerprint values with reasoning
    - Store: updated fingerprint on RecoveryEngineBaseline
    - Update fingerprint.last_updated and fingerprint.confidence

13. BUILD pre-computed context object:
    - Package everything into PreComputedContext:
      → Training events grouped by day (raw data for LLM)
      → Sleep summaries for last 5 nights
      → Nutrition summaries for last 5 days
      → Wellness data (energy, soreness, stress) for last 5 days
      → Pre-check results (injury flags, illness, break, menstrual phase)
      → Acute:chronic ratio
      → Data completeness score
      → Recent performance summaries (text)
      → Active warnings list
      → Active patterns relevant to recovery (from Pattern collection)
      → Caffeine and alcohol data from last 5 days

14. STORE pre-computed context:
    - Write to RecoveryEngineBaseline.pre_computed
    - Update RecoveryEngineBaseline.updated_at
    - This is now ready for the morning trigger
```

### Output of nightly job

The `RecoveryEngineBaseline` document is updated with:
- Fresh fingerprint parameters (from LLM)
- Fresh pre-computed context (from code + data gathering)
- Everything the morning trigger needs EXCEPT today's sleep and wellness

---

## Stage 2: Morning Assessment

Triggered when a SleepEvent for today is created. This can happen via:
- Morning voice conversation (post-conversation pipeline extracts SleepEvent)
- UI sleep logging (direct SleepEvent creation)

### Trigger mechanism

**Option A — Part of post-conversation pipeline:**
After Flow 4 (Memory Update), if the conversation produced a SleepEvent for today → run recovery assessment as a new step.

**Option B — Separate trigger on SleepEvent creation:**
The SleepEvent service's `create()` method fires a recovery assessment function after storing the event. Works for both voice and UI-logged sleep.

**Recommendation:** Option B — because it handles both voice and UI paths with one trigger. The function is the same regardless of how sleep was logged.

### Step-by-step flow

```
1. SleepEvent for today is created (trigger fires)

2. CHECK if recovery should run:
   - Does RecoveryEngineBaseline exist for this user? If no → skip
   - Is onboarding_complete? If no → skip
   - Does a RecoveryAssessment already exist for today? If yes → skip
     (don't recompute if already done today)
   - Does pre_computed context exist? If no → skip
     (nightly job hasn't run yet — edge case for brand new users)

3. FETCH RecoveryEngineBaseline document
   - Get: fingerprint + pre_computed context

4. FETCH today's fresh data:

   4a. Today's sleep event (the trigger)
       - duration_hours, sleep_quality, disruptions,
         time_to_fall_asleep_minutes

   4b. Today's energy event (if exists)
       - energy_level, trend

   4c. Today's recovery check-in (if exists)
       - overall_soreness, overall_fatigue, readiness_to_train,
         soreness_areas

   4d. Any other morning data:
       - MentalStateEvent (stress, mood, motivation)
       - Any illness or injury mentions from today

   4e. User's self-report summary
       - From today's conversation transcript (if voice-logged)
       - What the user said about how they feel

5. FETCH active patterns relevant to recovery
   - From: Pattern collection (confirmed or emerging patterns
     involving sleep, training, recovery, energy modules)
   - From: UserActivePatterns (any instances currently tracking)

6. BUILD full context package for LLM:
   - Pre-computed context (from nightly job):
     → Training data grouped by day
     → Historical sleep/nutrition/wellness summaries
     → Pre-check results (injury, illness, break, menstrual phase)
     → Acute:chronic ratio
     → Warnings
     → Performance summaries
   - Personal fingerprint parameters:
     → deposit_rate, debt_tolerance, sleep_sensitivity, etc.
   - Today's fresh inputs:
     → Sleep data
     → Energy level
     → Soreness report
     → Stress/mood
     → User's self-report
   - Active patterns:
     → Any confirmed patterns relevant to today's state
   - Runbook instructions:
     → The reasoning protocol (Steps 3-8, 10, 12 from the runbook)
     → Priority rules
     → Output schema specification

7. ONE LLM CALL — the assessment:

   The LLM receives the full context package and follows the runbook:

   a. Map exercises from training events to body areas
      (bench press → upper body, squats → lower body, etc.)

   b. Rate acute load per sub-account
      (lower body: high, upper body: moderate, core: low, cardio: low)

   c. Assess deposit quality from last 3 nights
      (strong / adequate / poor / very poor — weighted 60/30/10)

   d. Check systemic fatigue — bank state
      (RPE trend, consecutive hard days, deposit quality trend,
       motivation trend → full / moderate / low / depleted)

   e. Apply dynamic factor weights
      (streak scores — 3 bad sleep nights = high weight, etc.)

   f. Calculate sub-account balances (0-100)
      (using all above + personal fingerprint parameters)

   g. Identify training phase
      (from volume trends — accumulation / overreaching / deload /
       maintenance / undetermined)

   h. Check warnings
      (overreaching risk, deload overdue, plateau, etc.)

   i. Apply readiness overlay
      (what this means for today's training)

   j. Reference active patterns if relevant
      ("last 6 times you had poor sleep after hard training,
        energy was 4/10 next day")

   k. Generate narrative
      (150-250 words, grounded in athlete's own data, no scores)

   LLM returns: structured RecoveryAssessment output (JSON matching schema)

8. VALIDATE output (pure code):
   - All required fields present
   - Balances within 0-100 range
   - Bank state is valid enum value
   - Narrative exists and is non-empty
   - Phase is valid enum value
   - If validation fails → log error, don't store, don't show user

9. STORE RecoveryAssessment document:
   - Collection: RecoveryAssessment
   - One document per user per day
   - Set computed_at to now
   - Set feedback_rating to null (user hasn't rated yet)

10. Assessment is now available:
    - Home screen recovery card reads from RecoveryAssessment
    - Detail view reads from RecoveryAssessment
    - Cached for the rest of the day
    - No recomputation until tomorrow's sleep is logged
```

### Output of morning trigger

A `RecoveryAssessment` document containing:
- Sub-account balances (0-100) for lower body, upper body, core, cardiovascular
- Bank state (full / moderate / low / depleted)
- Training phase
- Key factors (3-5 most important signals)
- Warnings
- Readiness recommendation
- Narrative (human-readable, 150-250 words)
- Confidence level
- Data completeness
- User's self-report
- Input summaries (sleep, training, nutrition, stress)

---

## Error Handling

| Error Scenario | What Happens |
|---|---|
| Nightly job fails for a user | Pre-computed context is stale (from last successful run). Morning trigger still works with stale context — slightly less accurate but functional. |
| Morning LLM call fails | No RecoveryAssessment for today. User sees "Recovery assessment unavailable today." Retry on next app open. |
| Morning LLM returns invalid output | Don't store. Log error. Same as LLM call failure. |
| Sleep logged twice in one day | Second SleepEvent triggers recovery check, but step 2 sees existing assessment → skips. |
| No pre-computed context (brand new user, nightly hasn't run yet) | Skip recovery for today. After tonight's nightly run, tomorrow will work. |
| Onboarding incomplete | Recovery doesn't run. User is prompted to complete onboarding. |

---

## Worker Integration

```
Nightly Worker (existing, sequential):
├── Job 1: Memory Refresh (baselines, templates, mentions)
├── Job 2: Pattern Lifecycle (evaluate, archive, stats)
└── Job 3: Recovery Pre-computation (NEW)
    ├── Steps 1-11: Code (data fetch, pre-checks, computations)
    ├── Step 12: LLM call (fingerprint update)
    ├── Step 13-14: Code (build and store pre-computed context)
    └── Duration estimate: ~30-60s per user
        (one LLM call for fingerprint, rest is DB queries)

Morning Trigger (NEW):
├── Triggered by: SleepEvent creation (voice or UI)
├── Steps 1-6: Code (fetch and assemble context)
├── Step 7: LLM call (the assessment)
├── Steps 8-10: Code (validate and store)
└── Duration estimate: ~15-30s per user
    (one LLM call, lighter than nightly)
```

---

## Data Flow Diagram

```
                    NIGHTLY JOB
                    ───────────
                         │
    ┌────────────────────┼────────────────────┐
    │                    │                    │
    ▼                    ▼                    ▼
 Fetch 21 days     Fetch 7 days         Fetch 7 days
 TrainingEvent     SleepEvent           All other events
                   EnergyEvent          (wellness, stress,
                   RecoveryCheckin      injury, illness, etc.)
                   NutritionEvent
    │                    │                    │
    └────────────────────┼────────────────────┘
                         │
                         ▼
              Pre-checks (code)
              ├── Injury/illness flags
              ├── Break detection
              ├── Menstrual phase
              ├── Acute:chronic ratio
              └── Data completeness
                         │
                         ▼
              Fingerprint update (LLM)
              ├── Send: 21 days of data
              ├── Receive: updated parameters
              └── Store on RecoveryEngineBaseline
                         │
                         ▼
              Build & store pre-computed context
              └── RecoveryEngineBaseline.pre_computed
                         │
    ═════════════════════╪═══════════════════════
                         │
                    MORNING TRIGGER
                    ──────────────
                         │
                         ▼
              SleepEvent created (today)
                         │
                         ▼
              Fetch pre-computed context
              + today's sleep/wellness
              + active patterns
                         │
                         ▼
              Full assessment (LLM)
              ├── Send: context + runbook
              ├── Receive: structured output
              └── Validate
                         │
                         ▼
              Store RecoveryAssessment
              └── Available on home screen
```

---

## Summary

| Aspect | Decision |
|---|---|
| Nightly job | Job 3 in existing worker. Code gathers data + LLM updates fingerprint daily. |
| Morning trigger | Fired by SleepEvent creation. One LLM call produces the assessment. |
| LLM calls per day | Two: one nightly (fingerprint), one morning (assessment). |
| Total LLM calls per user per day | Two for recovery + whatever other jobs run. |
| Data window | 21 days for training, 7 days for wellness, 5 days emphasized. |
| Storage | RecoveryEngineBaseline (persistent) + RecoveryAssessment (daily). |
| Recomputation | Once per day. No recomputation between workouts. |
| Error handling | Graceful degradation — stale context is better than no context. |
