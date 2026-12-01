# Recovery — Design, Philosophy & Engine

> **What this file is:** The complete design document for CalorifyAI's recovery feature. Defines what recovery means in our product, how we assess it without hardware/wearable data, the three-layer framework, the bootstrapping approach for new users, and what the user experience looks like at every stage.
>
> **Key principle:** We are a subjective-first, voice-powered fitness tracker. We do not have HRV, heart rate, or sleep stage data. Our recovery assessment is built entirely from the user's own reported data, training performance as proof of recovery, and exercise science as a foundation. Research supports that comprehensive subjective tracking is as effective as HRV for predicting performance and injury risk.

---

## What Recovery Means in Our Product

Recovery answers one question: **"Given everything your body has been through recently and how you feel right now, where do you stand and how should you approach today's training?"**

Recovery is NOT:
- A single score or percentage (we can't justify that precision without physiological sensors)
- A binary "recovered / not recovered"
- Just about soreness (soreness is a symptom, not a measure of recovery)
- Just about yesterday (recovery is cumulative across days)

Recovery IS:
- A multi-dimensional assessment of the user's readiness
- Specific to body areas (which muscle groups are fresh vs recently worked)
- Informed by the user's personal baseline (what works for THEM)
- Grounded in exercise science (what we know about human physiology)
- Actionable (helps the user decide how to approach today's training)

### The Core Definition

Recovery is the process of returning to (or exceeding) the performance baseline established by previous training. This follows the **Stimulus-Recovery-Adaptation (SRA) cycle:**

1. **Stimulus:** Training creates stress on the body (muscular, neural, metabolic, hormonal)
2. **Recovery:** The body repairs and rebuilds (requires sleep, nutrition, time, low stress)
3. **Adaptation:** If recovery is adequate, the body supercompensates — becoming slightly stronger/fitter than before

Three outcomes after recovery:
- **Adapted:** Performance meets or exceeds previous baseline. Recovery was successful. Whatever the user did (sleep, nutrition, rest) was adequate.
- **Baseline:** Performance matches previous level exactly. Recovery was sufficient but no supercompensation occurred.
- **Under-recovered:** Performance is below previous baseline despite best effort. Recovery was insufficient — something needs to change.

The goal of our recovery feature: **maximize the frequency of adapted/baseline outcomes and minimize under-recovered outcomes** by helping users understand what affects THEIR recovery and make informed decisions.

---

## Why Performance Is the Proof of Recovery

Everything else — sleep, nutrition, stress, soreness — are INPUTS to recovery. Whether recovery actually happened is proven by one thing: **can you perform at or above your previous level?**

If someone sleeps 6 hours, eats 100g protein, and has moderate stress — but their training performance is consistently at or above baseline over weeks — then BY DEFINITION they are recovering adequately. Whatever they're doing works for them. We don't argue with evidence.

This is the foundation of our approach: **performance-anchored, input-informed.**

- **Performance sets and validates the baseline.** If the user has been performing well for 30 days, everything they did during that period (sleep patterns, nutrition, training frequency) becomes THEIR proven recovery profile.
- **Inputs give early warning.** If sleep drops or stress spikes, we flag it BEFORE performance degrades — because inputs are leading indicators. Performance is a lagging indicator.
- **Both together give a complete picture** without needing a single wearable.

### How We Measure Performance

Performance is not just weight × reps. It includes:

- **Volume:** Total work done (sets × reps × weight). Compared against baseline for that muscle group/session type.
- **RPE for the same load:** Are the same weights feeling harder? RPE going from 7 to 9 for the same weight over 2-3 weeks signals declining recovery even though the numbers look the same.
- **Session quality:** What the user said during the workout — "felt strong" vs "had to grind through" vs "couldn't finish."
- **Consistency:** Are they skipping sessions? Cutting sessions short? These are indirect performance indicators.
- **The post-workout performance summary:** An LLM-generated summary after each workout that captures intention vs outcome, how the session compared to baseline/template, what the user reported feeling, and whether any issues were noted. This summary is stored and used for historical recovery assessment.

### The Post-Workout Performance Summary

After every workout, the system generates a contextual summary capturing:

- What exercises were done, volume, intensity
- How it compares to template or historical similar sessions
- RPE and performance quality
- Anything the user said during the workout (felt strong, couldn't push, felt weak, etc.)
- Pre-workout context (sleep, energy, soreness reported before starting)
- Whether session was cut short or exercises were skipped
- Whether this was an intentional light day or forced light day

Example summaries:

> "Push day. Volume 3800kg (vs usual 4200kg, -10%). User reported feeling decent pre-workout but noted 5h sleep. RPE averaged 8.5 (usually 7). Said 'couldn't push the last two sets' on bench press. Cut session 10 min short. Likely affected by accumulated sleep debt. Not an intentional deload."

> "Push day. Volume 4500kg (above usual 4200kg, +7%). New PR on bench — 52.5kg x 8. User felt strong, reported 8h sleep and energy 8/10. Said 'best session this week.' Performance aligns with good recovery indicators."

> "Light recovery session. User said 'taking it easy today' pre-workout. Did 50% of usual volume. Intentional deload, not a performance issue."

These summaries serve double duty: user-facing (the enriched workout view) AND system-facing (the recovery engine uses them to assess historical recovery quality).

---

## The Three-Layer Framework

### Layer 1: Recent Window (Last 5-7 Days)

"What has your body been through recently?"

This is the current state snapshot, gathered from daily conversations:

**Sleep (heaviest weight):**
- Duration over the last 3-5 nights (not just last night)
- Quality ratings
- Sleep debt accumulation (three nights of 5.5h is worse than one night of 4h followed by two of 8h)
- Compared against their personal baseline

**Training load per muscle group:**
- Which muscles were trained and when
- Volume and intensity (RPE) for each session
- Time since last session per muscle group
- Whether recent load is within their normal range or spiking

**Nutrition:**
- Protein intake over recent days (adequate for recovery?)
- Calorie intake (deficit impairs recovery)
- Meal timing relative to training

**Physical signals:**
- Reported soreness (where, severity, type — DOMS vs sharp pain)
- Energy level and trend (stable, declining, crashed)
- Fatigue levels
- Active injuries

**External factors:**
- Stress level (work, life, relationships)
- Travel or schedule disruption
- Illness
- Menstrual cycle phase (affects recovery timeline)

### Layer 2: Personal Baseline (Built Over Weeks/Months)

"What is normal for YOU?"

This is derived from training performance as proof. When a user performs well consistently over a period, everything they did during that period becomes their personal recovery profile:

- How long do their legs typically take to recover after heavy sessions?
- What's their typical sleep duration?
- What happens to their performance when sleep drops below their usual?
- How does their body respond to volume spikes?
- What's their typical energy pattern through the week?
- What RPE is normal for them on working sets?

**How the baseline is established:**

1. Look at 30 days of training performance data
2. Identify periods where performance was stable or improving (adapted state)
3. Capture everything around those periods — sleep patterns, nutrition, training frequency, recovery timeline per muscle group
4. This becomes THEIR baseline: "when you sleep 6.5h, eat 130g protein, and train 4x/week — you perform well"

**How the baseline evolves:**

The baseline is not static. It shifts as the user progresses:
- A beginner's recovery needs change rapidly as they adapt
- An intermediate's baseline shifts more slowly
- The nightly job refreshes baselines from the most recent 14 days of data
- If the user changes their program (new exercises, more volume), the baseline adjusts

**Layer 1 is compared against Layer 2 to produce the assessment.** "You slept 5h" only becomes meaningful when we know your baseline is 7h. "You did 20 sets for legs" only matters when we know you usually do 14.

### Layer 3: Physiological Norms (Guardrails + Early Stage Scaffold)

"What does exercise science tell us?"

This layer serves two purposes:

**Purpose 1: Guardrails (always active)**

Evidence-based minimums that apply universally, regardless of personal baseline:
- Sleep consistently below 6h: always flag, even if user's baseline is 6h. Long-term injury risk and hormonal disruption are real.
- Cumulative weekly volume spiking >30% above recent average: injury risk factor
- Training the same muscle group at high intensity on consecutive days: flag for awareness
- Active illness + hard training: always flag
- Training through escalating pain (not DOMS): always flag
- Very high RPE (9-10) across all sets for multiple sessions: neural fatigue risk

These guardrails never override the assessment but add a note: "Your performance has been fine on 5.5h sleep, but sustained sleep below 6h increases injury risk over time."

**Purpose 2: Scaffold for new users (first 1-2 weeks)**

Before personal baselines exist, Layer 3 provides intelligent defaults:
- General muscle group recovery timelines (legs: 48-72h, upper body: 48h, smaller muscles: 24-48h)
- Sleep recommendations grounded in research
- Training frequency norms (2-3x per muscle group per week)
- The effect of training variables on recovery demand (close to failure = more recovery needed, new exercises = more recovery needed, eccentric emphasis = more recovery needed)

These are replaced by personal data as it accumulates. The transition is gradual: "Based on general guidelines..." becomes "Based on your data..." over 2-3 weeks.

---

## Five Core Recovery Factors

Weighted roughly in this order of importance:

### 1. Sleep

The single most important recovery factor. Nothing compensates for consistently poor sleep. Sleep is where growth hormone peaks, cortisol drops, muscle protein synthesis peaks, and neural recovery occurs.

What we track: duration, quality rating, disruptions, consistency across nights.

What matters: not just one night, but the TREND. Three consecutive short nights create sleep debt that a single good night doesn't erase.

### 2. Training Load

What the body has been asked to do recently. Both the absolute load and the load RELATIVE TO BASELINE matter.

What we track: volume per muscle group, RPE, session frequency, exercise selection.

What matters: cumulative load over 5-7 days compared to what the user is adapted to. A spike above baseline (even from a single hard session) increases recovery demand.

Factors that increase recovery demand for a given session:
- Higher RPE / closer to failure
- New or unfamiliar exercises
- Eccentric-heavy or lengthened-position exercises
- Short rest periods between sets
- Higher total volume than usual
- Higher frequency for a muscle group than usual

### 3. Nutrition

Adequate fuel and building blocks for repair. The body cannot recover without sufficient protein and calories.

What we track: daily protein intake, calorie intake, meal timing relative to training.

What matters: protein adequacy (rough target: 1.6-2.2g per kg bodyweight), calorie sufficiency (deficit impairs recovery), and consistency over days.

### 4. Stress and External Factors

Physical and mental stress share the same hormonal response. Work deadlines + hard training = double recovery demand.

What we track: stress levels, mood, motivation, travel, life events, menstrual cycle phase, active illness.

What matters: these COMPOUND with training stress. A user handling work stress + hard training + poor sleep is under triple load, even if each factor individually seems manageable.

### 5. Physical Signals

What the user reports feeling in their body. These are informational, not primary drivers.

What we track: soreness (location, severity, type), energy level, fatigue, motivation, active injuries.

**Important: Soreness is not a primary recovery factor.**

Soreness (DOMS) is a normal response to training stimulus. It does NOT mean the muscle is damaged or that training should stop:
- DOMS peaks at 48-72h and resolves on its own
- Mild-to-moderate soreness (2-5/10) is completely normal and trainable
- Training through DOMS (lighter weight, proper warmup) actually helps it resolve faster
- Experienced athletes rarely experience significant DOMS from their regular training
- The same soreness level means different things at different training stages — 5/10 is normal for a beginner, unusual for an advanced lifter

Soreness DOES matter when:
- It persists beyond the user's typical recovery timeline
- It's combined with other negative signals (sleep debt + soreness + low energy)
- It's sharp or joint-based (not DOMS — potential injury)
- It's 7+/10 severity (unusual, indicates either very novel stimulus or something wrong)
- It's trending upward across consecutive check-ins

Soreness informs WHAT to train (avoid sore muscle groups if severe), not WHETHER to train.

---

## The Three-State Output

The recovery assessment produces one of three states, always with specific reasons:

### Ready

Sleep has been adequate over recent days. Training load is within normal range. Nutrition is sufficient. No significant stress spikes. Energy is at or above baseline. Physical signals are fine. User feels good.

→ "All signals look good. Train as planned."

### Moderate

One or two factors are deviating from baseline. Maybe sleep has been short for 2 nights, OR training load spiked this week, OR stress is elevated. Not everything is compounding.

→ "You can train, but be aware: [specific context]."

Example: "You've averaged 5.5h sleep over 3 nights. Your volume tends to drop 15% when this happens. Upper body is fresh — legs were hit hard 24h ago."

### Low

Multiple factors compounding over days. Sleep debt building AND high training load AND elevated stress or illness. The cumulative picture suggests the body needs a lighter approach.

→ "Multiple signals suggest taking it easier today: [specific context]."

Example: "Sleep has been under 6h for 3 nights, you've trained hard 4 of the last 5 days, and you reported stress 8/10. Last time this combination happened, it took 2 rest days before energy normalized."

### Rules for the output

- **Always show WHY.** Never just a state — always the specific factors.
- **Always show historical context when available.** "Last time you were in this state..." is our killer feature.
- **Always show the user's self-report alongside the assessment.** If they said "I feel great" but the assessment is "Moderate" — show both, don't hide their input.
- **Never say "don't train."** Frame as information and awareness, not commands.
- **Soreness informs training selection, not recovery state.** "Legs sore, upper body is fresh" — not "Low recovery because you're sore."

---

## Per Muscle Group Readiness

Recovery includes a muscle-group-aware view. Not fake precision ("quads 73% recovered") but practical information:

**What we show per muscle group:**
- When it was last trained and how hard (from TrainingEvent)
- Whether the user reported soreness there (from RecoveryCheckinEvent)
- Their typical recovery timeline for that group at that intensity (from RecoveryMemory baselines, or their self-reported estimate during onboarding)

**The output is simple:**
- "Chest: trained 72h ago. No complaints. Fresh."
- "Legs: trained 24h ago, heavy session. You typically need 48h for legs. Recovering."
- "Shoulders: nagging pain mentioned twice this week. Be cautious with overhead pressing."

We're not saying "don't train legs." We're saying "legs were worked 24h ago and you typically need 48h." The user draws the obvious conclusion.

---

## Bootstrapping: New Users and Sparse Data

### The Problem

Our recovery engine needs personal baselines to be maximally useful. But a new user has no data. If the first few days of recovery insights are useless or generic, the user churns before experiencing the real value.

### The Solution: Three Sources of Intelligence

At any point in time, we have up to three sources of intelligence available:

1. **What they told us** — onboarding conversation + daily check-ins
2. **What science tells us** — exercise physiology applied to what they just did
3. **What their data shows** — grows over time, eventually becomes primary

On day 1: sources 1 + 2.
By day 7: sources 1 + 2 + emerging source 3.
By day 30: primarily source 3, with 1 and 2 as supplements.

The experience never feels dumb because we always have at least two sources available.

### Onboarding: The First Conversation

The first conversation naturally gathers enough context to bootstrap recovery intelligence. Topics to cover:

**Training history and current state:**
- How long they've been training (experience level)
- Current training frequency and split
- How recent training has been going — progressing, plateauing, or struggling
- Rough intensity — are they pushing hard or moderate

**Recovery self-assessment:**
- How quickly they typically bounce back after hard sessions
- Which body areas tend to stay sore longest
- Whether their current schedule feels sustainable or they're feeling beat up

**Sleep habits:**
- Typical hours per night
- Whether they feel rested when waking up

**Nutrition basics:**
- Rough protein awareness
- Whether they eat around training

**Active issues:**
- Current injuries, nagging pains
- Current illness

**External context:**
- Current stress level
- For females — cycle-related training effects

This takes 3-5 minutes of natural voice conversation. The user experiences it as "this app is asking smart questions" — not a questionnaire.

### Stage Progression

**Days 1-3: Onboarding + science**
- Recovery assessment uses onboarding data + exercise science
- Per muscle group: based on what they trained + general recovery timelines + their self-reported recovery speed
- Example: "You trained heavy legs today — squats, RDLs, 60 minutes. You mentioned you usually bounce back from legs in about 2 days. Good sleep tonight will help — aim for your usual 7 hours."
- Feels intelligent because it references THEIR answers + real exercise science

**Days 4-7: Early pattern recognition**
- We start seeing their actual data — sleep patterns, training patterns, how they report feeling
- Can compare "you slept well + reported good energy" vs "you slept poorly + reported fatigue"
- Recovery gets slightly more personal: "Last session you reported feeling strong after 7h sleep. Today you slept 5.5h — you might notice the difference."

**Days 7-14: Emerging baselines**
- Enough data to see their real recovery patterns
- Can start building muscle-group-specific timelines: "Your legs seem to need about 48h based on your first 2 weeks"
- Training performance data starts allowing comparison

**Days 14-30: Baseline forming**
- Personal baselines solidifying
- Training performance trends visible
- Recovery assessment is now primarily data-driven
- Transition from "based on general guidelines" to "based on your data"

**Day 30+: Full engine**
- Performance-anchored baseline established
- Deviation detection active
- Historical parallels available ("last time this happened...")
- Patterns discovered and integrated

### Handling Inconsistent Loggers

Users who log sporadically (2-3 times per week with gaps):

- **Work with what we have.** Partial data is better than no data.
- **Acknowledge gaps honestly.** "We don't have your sleep data for the last few nights — that affects how accurately we can assess recovery."
- **Gently show the value of more data.** "The more you tell us about your sleep and how you feel, the more personalized your recovery insights become."
- **Never make up data to fill gaps.** Sparse baselines with honest caveats > fake comprehensive assessments.

---

## Connecting Recovery to Patterns

Recovery and patterns overlap naturally. Many patterns ARE recovery patterns:

- "Hard training + poor sleep → low energy" is both a pattern and a recovery insight
- "Active recovery after leg day → faster recovery" is both a positive pattern and a recovery recommendation
- "Your bench stalls during high-stress weeks" connects stress to training performance through recovery

When a user's recovery state is driven by a factor that matches a confirmed pattern, the recovery view should surface that pattern:

"Recovery: Moderate. You slept 5.5h after a hard session. Pattern: the last 6 times this happened, your next-day energy averaged 4/10. The 2 times you slept 7+ after hard sessions, energy was fine."

The pattern provides historical evidence that makes the recovery assessment credible and personal.

---

## What the User Sees

### On the Home Screen

A recovery card showing:
- The three-state indicator (Ready / Moderate / Low)
- The primary reason in one line ("Sleep debt building — 3 nights below 6h")
- Muscle group quick view ("Legs: recovering. Upper body: fresh.")

### On Tap (Detail View)

**Overall state with reasons:**
All five factors listed with their current status relative to baseline.

**Per muscle group readiness:**
When each was last trained, how hard, estimated readiness based on their personal recovery timeline.

**Historical parallel (when available):**
"Last time you had similar signals..." with what happened.

**Current self-report:**
What the user said today about how they feel — always shown, never hidden.

---

## Schema Requirements

### What exists and is sufficient:
- `RecoveryCheckinEvent` — soreness, fatigue, readiness
- `RecoveryActionEvent` — what they did for recovery
- `RecoveryMemory` with `RecoveryBaselines` — per-intensity recovery profiles
- `SleepEvent`, `EnergyEvent`, `TrainingEvent`, `NutritionEvent` — all inputs
- `MentalStateEvent`, `ContextualEvent`, `MenstrualCycleEvent`, `InjuryEvent`, `IllnessEvent` — external factors

### What needs to be added:
- **Post-workout performance summary** — stored on the Conversation document as `performance_summary` field. Generated as a new step in the post-conversation pipeline (after Flow 4: Memory Update). LLM-generated summary capturing intention vs outcome, session quality, and context. Used both for the user-facing workout view and the recovery engine's historical assessment.

### What does NOT need to change:
- No new modules
- No new event types
- No new memory schemas
- The computation layer reads from existing data and produces the assessment at query time

---

## Finalized Engine Architecture

### How Recovery Assessment Works

**Step 1 — Code gathers context:**
- Last 5-7 days of events across ALL modules (Sleep, Training, Nutrition, Energy, Recovery, MentalState, Contextual, MenstrualCycle, Injury, Illness, Caffeine, Alcohol, Supplements)
- User's personal baselines from module memories
- User profile (training type, experience level, goals)
- Recent post-workout performance summaries from Conversation documents
- Active patterns relevant to recovery
- Today's self-reported state (if available)

**Step 2 — LLM interprets and assesses:**
Receives the full context package. The LLM:
- Maps exercises to body areas (bench press → chest/shoulders/triceps) using inherent exercise science knowledge — no hardcoded mapping needed
- Determines load per body area from training events
- Compares against user's personal recovery baselines
- Factors in systemic signals (sleep trend, nutrition, stress, menstrual phase)
- Produces per-body-area readiness
- Identifies historical parallels from past performance summaries and patterns
- Adapts interpretation to the user's sport/training type (runner vs lifter vs swimmer etc.)
- Returns structured output with overall state, reasons, body areas, and historical context

**Step 3 — Code stores and presents:**
- Renders on home screen and detail view
- Caches to avoid re-computing on every interaction
- Cache invalidated when new data arrives

### When It Runs
On-demand — fresh computation each time the user opens the app. One LLM call with structured output.

### Why LLM (Not Hardcoded Rules)
The product serves all athlete types — bodybuilders, runners, swimmers, team sport athletes, beginners, professionals. Hardcoding rules for each would be brittle and incomplete. The LLM adapts naturally:
- A runner's "heavy session" is different from a lifter's
- A beginner's DOMS means something different than a veteran's
- A powerlifter training to failure has different recovery needs than a bodybuilder doing moderate volume
- As the user progresses or changes sports, the LLM adapts without code changes

### All Modules Considered
Every module contributes to recovery assessment:

| Module | Role | Weight |
|---|---|---|
| Sleep | Primary recovery input | Heavy |
| Training | Creates recovery demand | Heavy |
| Nutrition | Fuels recovery (protein, calories) | Moderate |
| Energy | Systemic readiness signal | Moderate |
| Recovery (checkin) | Direct soreness/fatigue/readiness | Moderate |
| Mental State | Stress compounds with training stress | Light-moderate |
| Menstrual Cycle | Modifies recovery timelines by phase | Light-moderate |
| Injury | Hard constraint on specific areas | When present: heavy |
| Illness | Hard constraint on overall readiness | When present: heavy |
| Contextual | Travel, schedule disruption | Light |
| Caffeine | Affects sleep quality indirectly | Indirect |
| Alcohol | Directly impairs recovery | When present: moderate |
| Supplements | Supports recovery (creatine etc.) | Light |
| Body Composition | Long-term context | Minimal |
| Hunger/Satiety | Indirect nutrition signal | Minimal |
| Competition | Upcoming events affect planning | Contextual |

---

## Summary

Recovery in CalorifyAI is **performance-anchored, input-informed, personally calibrated.**

- **Performance** proves whether recovery happened (training results as ground truth)
- **Inputs** provide early warning before performance degrades (sleep, nutrition, stress, load)
- **Personal baselines** make every assessment specific to the individual (not population averages)
- **Exercise science** provides guardrails and bootstrapping intelligence for new users
- **Voice interface** makes data collection natural and rich, enabling comprehensive subjective tracking that research shows is as effective as HRV

The user experiences recovery as: "This app understands my body. It knows what I've been through, it knows what works for me, and it tells me things about myself I wouldn't have noticed."

From day 1, the experience is intelligent (smart questions + exercise science). By day 30, it's deeply personal (their own data + their own patterns). The longer they use it, the more valuable it becomes — creating a moat no competitor can replicate.
