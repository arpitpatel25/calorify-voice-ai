# Menstrual Cycle Tracking — Complete Feature Design

> **What this file is:** The complete design document for menstrual cycle tracking in CalorifyAI — philosophy, data model, computation flow, integration points, and how the cycle connects to every other system in the platform.
>
> **Who this is for:** Anyone building on or extending this feature. Covers the why, the what, and the how.

---

## Philosophy

### Why This Feature Exists

The menstrual cycle is the single most significant recurring physiological event that affects training performance, recovery capacity, sleep quality, nutrition needs, and energy levels for roughly half of all athletes. Any serious fitness tracking platform that ignores it is giving incomplete — and potentially harmful — guidance to female athletes.

Most fitness apps treat the menstrual cycle as an afterthought: a period tracker bolted onto a workout app. CalorifyAI takes a fundamentally different approach. **The cycle is an INPUT to every other system** — recovery scoring, training readiness, pattern detection, sleep analysis. It's not a standalone tracker; it's a core signal that makes everything else more accurate.

### How We're Different

**Period tracking apps (Flo, Clue):** Deep cycle tracking, symptom logging, predictions, fertile windows, contraception. They know cycles deeply but know nothing about training.

**Fitness apps (Strong, Hevy):** Deep training tracking. Most completely ignore the menstrual cycle. Some add a basic period toggle.

**CalorifyAI:** We track the cycle at the level needed to **inform training and recovery decisions**. We don't compete with Flo on cycle depth — we don't track cervical mucus or basal body temperature. Instead, we track what matters for athletic performance:

- What **phase** are you in today? (Determines expected energy, strength, recovery rate)
- What **symptoms** are affecting you? (Cramps, fatigue, insomnia → recovery impact)
- How does your cycle **compare to your baseline**? (Irregular? Longer than usual?)
- When is the **next period predicted**? (Plan heavy training before, not during)

### Core Principles

1. **The cycle is an input, not a feature.** It feeds recovery, patterns, and training readiness. The standalone screen exists for tracking and awareness, but the real value is how it makes every other system smarter.

2. **Track what affects training.** We track 11 symptoms — all chosen because they impact athletic performance (cramps → core work, fatigue → intensity, insomnia → recovery). We don't track symptoms that are medically interesting but athletically irrelevant.

3. **Simple predictions, honest uncertainty.** We use average cycle length from the user's own history. No ML, no population models. If we don't have enough data, we say so. We never pretend to be a medical-grade cycle predictor.

4. **Invisible to users who don't need it.** The entire module — home screen widget, navigation item, everything — is invisible to users who have never logged a menstrual cycle event. No assumptions, no awkward prompts.

5. **Privacy-first.** Menstrual data is sensitive. It's stored in its own collection, never shared with patterns that could be visible to others, and never used in any shareable reports.

---

## Data Model

### Collections

**`MenstrualCycleEvent`** — Individual logged events (period start, period end, daily symptoms).

**`MenstrualCycleMemory`** — Per-user singleton with computed baselines and current cycle state.

### Event Schema

```
MenstrualCycleEvent:
  # Standard BaseEvent fields (user_id, event_date, logged_via, etc.)

  event_type:        period_start | period_end | symptom_log | daily_log
  cycle_id:          Links events to a specific cycle (optional)
  cycle_phase:       menstrual | follicular | ovulation | luteal
  flow_intensity:    light | medium | heavy | spotting

  symptoms:          List of {symptom, severity(1-10)}
    Tracked symptoms:
      - cramps           (affects core training, overall intensity)
      - bloating          (affects comfort, body composition perception)
      - headache          (affects training willingness, concentration)
      - fatigue           (affects energy, recovery, training capacity)
      - mood_swings       (affects motivation, session quality perception)
      - breast_tenderness (affects certain movements — bench press, running)
      - acne              (not athletic but commonly tracked, affects confidence)
      - cravings          (affects nutrition adherence)
      - nausea            (affects training ability, nutrition intake)
      - back_pain         (affects deadlifts, squats, core work)
      - insomnia          (affects recovery, next-day performance)

  energy_level:      1-10 (cycle-specific energy, distinct from EnergyEvent)
  mood:              Free text
  training_impact:   no_impact | reduced_intensity | modified_workout | skipped
  notes:             Free text
```

### Memory Schema

```
MenstrualCycleMemory:
  baselines:
    average_cycle_length:            int (days, e.g., 28)
    average_period_duration:         int (days, e.g., 5)
    cycle_regularity:                regular | somewhat_regular | irregular
    typical_symptoms_by_phase:       {phase: [{symptom, avg_severity, occurrence_rate}]}
    typical_energy_by_phase:         {phase: float}
    typical_training_impact_by_phase: {phase: string}
    last_calculated:                 datetime

  current_cycle:
    cycle_id:                        string
    cycle_number:                    int (how many cycles tracked)
    started:                         datetime (most recent period_start)
    estimated_end:                   datetime (started + avg_cycle_length)
    current_phase:                   menstrual | follicular | ovulation | luteal
    current_day:                     int (1-indexed from period start)
    next_period_predicted:           datetime
```

---

## Computation Flow

### How Cycle State Gets Updated

There are exactly two triggers that update `current_cycle`. No other code path touches it.

#### Trigger 1: Nightly Worker (Daily Increment)

**When:** Every night, after Job 1 (Memory Refresh) completes for the user.

**What happens:**

```
Nightly Worker → _process_user()
  ├── Job 1: Memory Refresh (refreshes baselines — avg cycle length, typical symptoms, etc.)
  ├── Cycle State Update ← HERE
  │     1. Read MenstrualCycleMemory (just refreshed)
  │     2. Find cycle_start (from current_cycle.started or most recent period_start event)
  │     3. Calculate: current_day = (today - cycle_start).days + 1
  │     4. Calculate: current_phase = phase_from_day(current_day, avg_cycle_length)
  │     5. Calculate: next_period_predicted = cycle_start + avg_cycle_length
  │     6. Write to MenstrualCycleMemory.current_cycle
  ├── Job 2: Pattern Lifecycle
  └── Job 3: Recovery Pre-computation (reads current_cycle.current_phase for recovery assessment)
```

**Why after Job 1:** Job 1 refreshes baselines (average cycle length may change as more data comes in). The cycle state update uses these baselines. Job 3 (Recovery) reads the cycle phase for its assessment. So the order matters: baselines → cycle state → recovery.

**What if no period has ever been logged:** `update_cycle_state()` returns early with `"reason": "no_period_start_found"`. No error, no crash. The cycle state stays null. The recovery engine sees null phase and ignores menstrual factors.

#### Trigger 2: Post-Conversation Worker (Instant on Period Start)

**When:** A voice conversation produces a `MenstrualCycleEvent` with `event_type == "period_start"`.

**What happens:**

```
Voice conversation: "My period started today"
  → Post-conversation pipeline → Flow 1: Event Storage
    → MenstrualCycleEvent(event_type=period_start) created
  → Menstrual Cycle State hook ← HERE
    → on_period_start(user_id, db, event_date)
      1. Reset current_day = 1
      2. Set current_phase = "menstrual"
      3. Recalculate next_period_predicted = event_date + avg_cycle_length
      4. Write to MenstrualCycleMemory.current_cycle
  → Flow 2: Pattern Activation (continues normally)
  → Recovery Assessment (if sleep also logged — now has updated phase)
```

**Why instant:** If the user logs their period at 8 AM, they shouldn't have to wait until the nightly job runs at midnight to see "Day 1 · Period" on their home screen. The instant trigger gives immediate feedback.

### Phase Detection Logic

Pure math based on cycle day and average cycle length:

```
Day 1 to period_duration (default 5):                    → MENSTRUAL
Day period_duration+1 to ovulation_day-1:                → FOLLICULAR
Day ovulation_day to ovulation_day+2 (3-day window):     → OVULATION
Day ovulation_day+3 to end of cycle:                     → LUTEAL

Where:
  ovulation_day = avg_cycle_length - 14
  (Ovulation typically occurs ~14 days before the END of the cycle,
   regardless of total cycle length. This is the luteal phase constant.)
```

**Example for a 28-day cycle:**
- Days 1-5: Menstrual
- Days 6-13: Follicular
- Days 14-16: Ovulation
- Days 17-28: Luteal

**Example for a 32-day cycle:**
- Days 1-5: Menstrual
- Days 6-17: Follicular
- Days 18-20: Ovulation
- Days 21-32: Luteal

The luteal phase is always ~14 days. Longer cycles have a longer follicular phase.

### Period Prediction

```
next_period = last_period_start + average_cycle_length
```

- `average_cycle_length` is computed by Job 1 from the user's cycle history
- Default is 28 days if no history exists
- Updates nightly as more data comes in (more cycles → more accurate average)
- If current_day exceeds avg_cycle_length + 7, we log a warning (period may be missed/late) but don't auto-reset

### What Happens When a Period is Late

If the predicted date passes and no new period_start is logged:
- `current_day` keeps incrementing (day 29, 30, 31...)
- `current_phase` stays "luteal" (since day > ovulation window)
- After 7 days past expected, the nightly job logs a warning
- **We do NOT auto-create a period_start event or reset the cycle.** That's the user's data to log.
- The UI can show "Period expected 3 days ago" based on `next_period_predicted < today`

---

## Integration Points

### Recovery Engine

**File:** `calorify/pipeline/nightly_recovery_precompute.py`

The recovery engine reads `MenstrualCycleMemory.current_cycle.current_phase` during nightly pre-computation. It uses the phase to:

- Adjust bank withdrawal rates (menstrual + luteal phases have higher withdrawal)
- Flag pre-checks (menstrual phase detected → "menstrual phase may affect recovery")
- Inform the LLM fingerprint update (how this user's cycle affects their recovery pattern)

**Data flow:**
```
Nightly: Job 1 → Cycle State Update → Job 3 (Recovery Pre-compute)
                                         └── reads current_cycle.current_phase
Morning: Sleep logged → Recovery Assessment
                          └── uses pre-computed phase context from last night
```

### Pattern Engine

The pattern engine can detect cycle-related patterns:
- "Cramps always worst on days 1-2" (timing pattern)
- "Sleep quality drops in luteal phase" (correlation pattern)
- "Training volume decreases during period" (behavioral pattern)

These are discovered automatically through the normal pattern discovery pipeline — no special menstrual-specific pattern code needed. The `MenstrualCycleEvent` symptoms and `training_impact` fields provide the data.

### Sleep Analysis

The sleep UI shows impact factors — menstrual symptoms (especially insomnia, cramps, back_pain) can be cross-referenced with sleep quality. The sleep screen can show:
- "Cramps: 6/10 — may have affected sleep"
- "Cycle day 2 (menstrual phase) — sleep disturbances are common"

This is a UI-level cross-reference, not a backend computation.

### Training Readiness

The recovery engine's readiness recommendation already factors in the cycle phase. When the UI shows "Consider lighter loads today", part of that recommendation may be driven by "user is in luteal phase with elevated fatigue symptoms."

### Onboarding

The onboarding system has menstrual cycle as part of the recovery topic group. During onboarding conversations, the system asks about cycle regularity, typical length, and whether the user wants to track it. This populates the initial `MenstrualCycleMemory.baselines`.

---

## Data Capture Methods

### Voice Conversation (Primary)

User mentions cycle-related information during a conversation:
- "My period started yesterday"
- "Having really bad cramps today, like 7 out of 10"
- "I skipped my workout because of my period"
- "Feeling really bloated and tired, probably PMS"

The post-conversation extraction pipeline identifies `menstrual_cycle` module mentions and extracts `MenstrualCycleEvent` with the appropriate fields.

### Manual Logging (Future — Not Yet Built)

Similar to sleep manual logging, a dedicated endpoint for direct period/symptom logging from the app:
```
POST /v2/menstrual-cycle/log
{
    "event_type": "period_start",
    "flow_intensity": "heavy",
    "symptoms": [{"symptom": "cramps", "severity": 7}]
}
```

This endpoint does not exist yet. Currently, all menstrual data comes through voice conversations. Adding this endpoint would follow the same pattern as `POST /v2/sleep/log`.

### Question Engine (Proactive)

The voice AI question engine can proactively ask about cycle-related topics:
- "Based on your typical cycle, your period might be starting soon. Have you noticed any symptoms?"
- "Last time you mentioned cramps on day 1. How are you feeling today?"

These are generated by the question engine using `MenstrualCycleMemory.baselines.typical_symptoms_by_phase` and `current_cycle.current_day`.

---

## Privacy & Sensitivity

### Who Sees This Data

- **The user only.** Menstrual data is never included in any shared reports, challenge comparisons, or social features.
- **The recovery engine** reads the phase to adjust scores. The recovery narrative may mention "cycle phase affecting recovery" but never details symptoms.
- **Patterns** that involve menstrual data are tagged as private and never shared.

### Visibility Rules

- The menstrual cycle module is **invisible by default** on the home screen and navigation.
- It becomes visible only when:
  - The user has at least one `MenstrualCycleEvent` in their history, OR
  - The user explicitly enables it in settings
- There is no prompt, suggestion, or assumption about whether a user menstruates. The feature appears only when the user introduces the data.

---

## Edge Cases

### New User (No Cycle History)

- `current_cycle` stays null
- Recovery engine ignores menstrual factors
- Home screen doesn't show cycle widget
- If user logs first period_start during onboarding, cycle state initializes immediately

### Irregular Cycles

- `cycle_regularity` is set to "irregular" by baselines refresh
- Predictions still use average cycle length (best available estimate)
- The UI shows prediction with lower confidence: "Period expected around Mar 15 (your cycles vary)"
- Phase detection still works — it's relative to the last period_start

### Missed Period Logging

- User forgets to log period_start for a cycle
- current_day keeps incrementing past avg_cycle_length
- Next time they log period_start, cycle resets to day 1
- Average cycle length adjusts (this gap cycle may skew the average — Job 1's LLM can handle this intelligently by noting the gap)

### Menopause / Hormonal Conditions

- If no period events for 90+ days, the system doesn't panic
- current_phase stays "luteal" (last computed)
- Recovery engine may note "no recent cycle data" in pre-checks
- User can disable cycle tracking in settings if no longer relevant

### Birth Control

- Hormonal birth control can make cycles very regular (good for prediction) or suppress periods entirely
- The system handles both: regular cycles get accurate predictions, suppressed cycles get no prediction (no period_start events)
- No special birth control logic — the data speaks for itself

---

## Summary

| Aspect | Implementation |
|---|---|
| Data capture | Voice conversations (primary), future manual logging |
| Phase detection | Pure math: day-in-cycle → phase mapping |
| Predictions | Simple average of user's own cycle history |
| Nightly update | After Job 1 (Memory Refresh), before Job 3 (Recovery) |
| Instant update | Post-conversation hook on period_start events |
| Recovery integration | Phase read during nightly pre-compute + morning assessment |
| Pattern integration | Automatic — cycle events flow through normal pattern discovery |
| Privacy | Invisible by default, private patterns, no sharing |
| No LLM for computation | Phase detection + prediction = pure code, <1ms |
| LLM for extraction | Post-conversation pipeline extracts events from transcripts |
| LLM for baselines | Job 1 refreshes avg cycle length, typical symptoms |
