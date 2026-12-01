# Recovery Engine — Implementation Decisions

> **What this file is:** All implementation decisions made through discussion, covering how the recovery engine will actually be built. Complements RECOVERY_FRAMEWORK.md (the mental model) and RECOVERY_RUNBOOK.md (the protocol specification).
>
> **This document answers:** How do we collect data? When does the engine run? How do we compute things? What happens when data is missing? How do we handle new users?

---

## 1. Data Collection

### 1.1 Onboarding

Recovery-specific questions are part of the existing onboarding flow — not a separate onboarding. The depth of questions varies based on the user's training experience.

**Universal questions (asked of everyone):**
- How long have you been training consistently? (seeds: training age, bank strength, debt tolerance)
- What do you train — sports/activities? (seeds: sub-account mapping, sport category)
- How many days per week do you currently train? (seeds: chronic load baseline)
- How hard do you typically push? (seeds: intensity tendency)
- How's your sleep been — typical hours per night? (seeds: sleep baseline)
- Any current injuries or pain? (seeds: injury flags, affected sub-accounts)
- Male/female? (seeds: menstrual cycle tracking option)

**Depth questions (conditional on training age):**

If training age > 1 year:
- What does your typical week look like — do you follow a split?
- Are you in a hard training block right now, maintaining, or easing off?
- How quickly do you usually bounce back after hard sessions?
- Does one bad night of sleep noticeably affect your training?
- Which body areas tend to stay sore longest for you?

If training age < 6 months:
- Keep it simple. Don't ask about periodization, recovery speed, or training phases.
- Use beginner defaults for all parameters.

If female:
- Do you want to track your menstrual cycle? It can affect recovery and energy.

If competitive/has goals:
- Do you have any upcoming events, competitions, or target dates?

**Every onboarding answer maps to a specific personal fingerprint parameter.** The onboarding conversation IS the cold start parameter initialization. The LLM interprets the answers and assigns initial values.

### 1.2 Morning Check-In

**The morning conversation is the primary data collection point for recovery.**

The pre-conversation question engine already generates questions about sleep, energy, soreness, and how the user is feeling. These ARE recovery inputs. No separate recovery questionnaire is needed.

What gets captured in a typical morning conversation:
- Sleep duration and quality (the gate — see Section 2)
- Energy level
- Soreness — location and severity
- General feeling — motivation, fatigue
- Stress mentions
- Illness or pain mentions
- Any other relevant context (travel, life events, etc.)

All of this is logged as events (SleepEvent, EnergyEvent, RecoveryCheckinEvent, etc.) and feeds into the recovery engine.

**Push notification:** A morning notification prompts the user to log sleep. It can be done via voice (quick conversation) or via a simple UI interaction (tap hours + quality). Sleep logging is the trigger for the recovery engine.

### 1.3 Post-Workout Data

For recovery to assess training load impact, we need from each workout:
- Exercises performed (maps to body areas via LLM)
- Volume (sets × reps × weight / distance / duration)
- RPE (ideally per session, at minimum overall)
- Session completion (finished as planned, cut short, extended)
- Anything the user said during the workout about how they felt
- The post-workout performance summary (LLM-generated, stored on Conversation)

**Note:** Users may not always use workout mode. They might log via a quick conversation ("I did bench press and squats today, about an hour, felt pretty hard"). The engine works with whatever detail is provided — more detail = more accurate assessment.

---

## 2. Recovery Engine Trigger

### Sleep is the gate

The recovery engine produces a daily assessment. It ONLY runs after sleep is logged for that day.

**Rationale:** Sleep is the heaviest weight factor. Without it, the assessment is missing its most important input. Making sleep the trigger also trains users to log sleep consistently — it becomes the key that unlocks recovery insights.

**Flow:**
1. User logs sleep (via morning conversation or UI)
2. Sleep event is stored
3. Recovery engine runs
4. Assessment is cached for the day
5. User sees recovery on home screen

**If sleep isn't logged:**
- No recovery assessment is shown for that day
- When user eventually opens the app or starts a conversation, they're prompted: "How did you sleep last night? We need that to show your recovery."
- If they start a workout without logging sleep, the pre-workout conversation asks about sleep first

### 1.4 What if data is missing?

**Core principle: Never refuse to compute. Always compute with what we have. Always be transparent about what's missing.**

For any missing input:
1. Estimate from recent patterns or personal baseline when possible
2. Flag the estimation in the output
3. Reduce confidence level proportionally
4. Include in the narrative: "We estimated your sleep for Tuesday based on your recent pattern. Logging consistently helps us give more accurate assessments."

| Missing Input | Estimation Approach |
|---|---|
| Sleep for a previous day | Use average of recent logged nights |
| RPE for a session | Estimate from volume and intensity relative to baseline |
| Nutrition data | Treat as neutral — don't credit or penalize |
| Soreness / wellness | Assume moderate — don't assume full recovery |
| Multiple days of data | Lean conservative, increase estimation caveat |

**For cold start (no historical data):** Use onboarding-derived defaults. Flag everything as estimated with low confidence. This is expected and acknowledged in the narrative.

---

## 3. Engine Architecture — The Split Approach

The recovery engine is split into two parts to avoid one massive computation and to separate what needs today's data from what doesn't.

### Part A — Nightly Job (Pre-computation)

Runs as part of the existing nightly worker (alongside memory refresh and pattern lifecycle). Produces a pre-computed recovery context that's ready for the morning trigger.

**What it computes:**
- Personal fingerprint parameters (update/refine from recent data)
- Acute load per sub-account (last 5 days of training events)
- Exercise-to-body-area mapping for recent sessions
- Chronic load baseline (average weekly volume over 6 weeks)
- Acute:chronic ratio
- Training phase detection (from volume trends)
- Warning and flag checks (overreaching risk, deload overdue, etc.)
- Bank state indicators (RPE trends, consecutive hard days, etc.)

**What it stores:** A pre-computed recovery context document with all of the above, ready to be consumed by Part B.

**LLM involvement:** Partial LLM call for fingerprint parameter computation (interpreting the user's data to derive deposit rate, debt tolerance, etc.) and exercise-to-body-area mapping. These don't need today's sleep data.

### Part B — Morning Trigger (Final Assessment)

Runs after sleep is logged. Takes the pre-computed context from Part A and adds today's fresh inputs.

**What it receives:**
- Pre-computed context from Part A (load, fingerprint, phase, warnings)
- Today's sleep data (just logged)
- Today's morning wellness data (energy, soreness, how they feel)
- Any other morning conversation inputs

**What it produces:**
- Sub-account balances (0-100) with trend and confidence
- Bank state (full / moderate / low / depleted)
- Training phase label
- Key factors driving today's assessment
- Active warnings
- Readiness recommendation
- Confidence level
- Narrative

**LLM involvement:** One LLM call that synthesizes all inputs and produces the structured output + narrative. This is lighter than computing everything from scratch because Part A already did the heavy lifting.

**Storage:** The final assessment is stored in a RecoveryAssessment collection and cached for the day.

---

## 4. Personal Recovery Fingerprint Computation

### How parameters are computed

Personal parameters (deposit rate, debt tolerance, sleep sensitivity, etc.) are NOT arithmetic formulas. They require pattern recognition across the user's data — the same kind of judgment a coach makes by watching an athlete over weeks.

**Approach: LLM-interpreted.**

The nightly job feeds the LLM:
- Last 21 days of training events with RPE
- Sleep and wellness data for the same period
- Performance summaries
- Current parameter values (for continuity)

The LLM is asked to assess and update each parameter based on observed patterns:
- "After hard sessions, how many days until RPE returns to normal?" → deposit rate
- "How many consecutive hard sessions before fatigue signals appear?" → debt tolerance
- "How much does one bad night of sleep affect next-day RPE?" → sleep sensitivity
- etc.

**Update frequency:** Every 3-5 days via the nightly job. Not daily — parameters shouldn't swing wildly from day to day. Smoothed over the window to prevent instability.

### Cold start parameter initialization

For new users, the onboarding answers are interpreted by the LLM to assign initial parameter values:

"Beginner, trains 3x/week, sleeps 7h, says they bounce back in 2-3 days" → LLM assigns:
- Deposit rate: low-medium
- Debt tolerance: low
- Bank strength: low
- Sleep sensitivity: medium (default)
- etc.

These get refined as real data arrives over days 4-21.

---

## 5. Sub-Account Balance Computation

### How a coach would do it

A coach doesn't compute a formula. They look at the athlete and think:

"She did heavy squats and RDLs two days ago, RPE 9. She slept 6 hours last night — less than usual. She says her legs feel heavy. She trained legs hard 4 days ago too and was still sore from that. I'd say her legs are maybe 40-50% recovered. Upper body is fine — hasn't been hit in 4 days."

**This is exactly what the LLM does.**

The morning LLM call receives:
- Training events per body area for the last 5-7 days (with volume, RPE, timing)
- Personal recovery speed for each area (from fingerprint)
- Today's sleep and wellness data
- Current soreness reports per body area
- Bank state from pre-computation
- Personal deposit rate
- Any active injuries

And produces: a balance (0-100) for each sub-account with reasoning.

**The LLM IS the coach.** It has the training data, the personal context, and exercise science knowledge. It produces the balance through informed judgment — the same way a coach would.

---

## 6. Training Phase Detection

### Derived from data, not declared by user

Most recreational athletes don't plan in structured blocks. They just train. The body doesn't care about labels — it responds to the load pattern.

**How the engine determines phase:**
- Recent volume trending up vs longer-term average → accumulation-like
- Recent volume significantly above average (acute:chronic > 1.2) → overreaching-like
- Recent volume dropped 40-60% → deload-like
- Recent volume stable, RPE stable, performance stable → maintenance
- Stable load + flat performance for 4+ weeks → plateau (different from maintenance — needs more stimulus, not more rest)

The LLM reads the volume trend from the nightly pre-computation and assigns a phase label. This is interpretation, not arithmetic.

**For users who don't follow periodization:** The engine treats them as perpetually in "maintenance" or "accumulation" — whichever fits their recent data. No special handling needed. The body's response to load is the same regardless of whether the load was planned.

---

## 7. Exercise-to-Body-Area Mapping

### LLM-derived, not stored initially

The LLM inherently knows that bench press works chest/shoulders/triceps, squats work quads/hamstrings/glutes, etc. This knowledge covers any exercise the user logs, including unusual ones.

**When it happens:** During the nightly pre-computation (Part A). The LLM maps each recent training session's exercises to the four sub-accounts (lower body, upper body, core, cardiovascular) with load distribution.

**Why not stored:** Initially, we recompute each nightly run. This is simpler and handles exercise variations naturally. Optimization (caching mappings) can come later if needed.

---

## 8. Multiple Workouts Per Day

### Recovery updates the next morning, not between sessions

The consequences of workout 1 don't manifest within hours. Muscular fatigue takes 24-48h. CNS fatigue takes 48-96h.

**Decision:** Both sessions are captured as training events. The nightly job includes both in the acute load calculation. The morning recovery assessment reflects the combined load from both sessions.

**Exception:** If the user asks during the evening conversation "can I train again?" — the conversation LLM can use common sense based on what they did earlier. But this is the conversation being helpful, not the recovery engine formally updating.

---

## 9. Interaction with Existing Systems

### Morning conversation → Recovery engine

The morning conversation captures data (sleep, energy, soreness) and stores it as events. The recovery engine consumes events, not conversation transcripts directly. The flow is:

1. Morning conversation happens
2. Post-conversation pipeline extracts events (SleepEvent, EnergyEvent, etc.)
3. Sleep event triggers recovery engine (Part B)
4. Recovery assessment is produced and stored

**Note:** There's a dependency — the post-conversation pipeline needs to complete before the recovery engine can run. Sleep extraction must happen first.

### Nightly job integration

The recovery pre-computation (Part A) runs as a new job in the existing nightly worker, alongside memory refresh and pattern lifecycle. Three jobs, same worker, sequential:

1. Job 1: Memory Refresh (baselines, templates, mentions)
2. Job 2: Pattern Lifecycle (evaluate, archive, stats)
3. Job 3: Recovery Pre-computation (fingerprint, load, phase, warnings)

### Patterns → Recovery

The recovery engine should check for active confirmed patterns that are relevant to today's recovery assessment. For example, if there's a confirmed pattern "late caffeine → poor sleep" and the user had caffeine at 5pm yesterday — the recovery narrative can reference it.

This happens in the morning LLM call — active patterns are included in the context alongside all other inputs.

---

## 10. Storage

### New collection: RecoveryAssessment

One document per user per day. Stores the structured output from the morning trigger:

- Date
- Sub-account balances (0-100, trend, confidence)
- Bank state
- Training phase
- Key factors
- Warnings
- Readiness recommendation
- Confidence level
- Narrative
- Data completeness score
- Active scenarios
- Input summary (what data was available vs estimated)

### Pre-computed context (from nightly job)

Stored as a temporary document or field on an existing document (e.g., RecoveryMemory). Overwritten each night. Contains:

- Acute load per sub-account
- Chronic load baseline
- Acute:chronic ratio
- Personal fingerprint parameters
- Training phase
- Warnings and flags
- Exercise-to-body-area mappings

---

## 11. User Feedback and Disagreement

### Star Rating on Recovery Assessment

Users cannot override or change the recovery assessment. They can provide feedback via a star rating on each day's recovery.

**Purpose:** Track user satisfaction with recovery accuracy over time. If a user consistently rates poorly, that's a signal the personal parameters need adjustment — but this is a future optimization, not a v1 correction mechanism.

**Schema:** The `RecoveryAssessment` document includes a `feedback_rating` field (1-5 stars, nullable).

**What we do NOT do:**
- No override mechanism ("I actually feel fine" doesn't change the assessment)
- No real-time parameter adjustment from feedback
- No explanation prompt ("why did you rate this low?") — keep it simple

---

## 12. Cold Start UX

### No UI difference between cold start and established

From the user's perspective, recovery is always there from day one. There is no "calibration phase" banner or "we're still learning" message visible.

**How this works:**
1. User completes onboarding (including recovery-specific questions)
2. LLM derives initial fingerprint parameters from onboarding
3. First morning after onboarding: sleep logged → recovery assessment produced
4. Assessment uses onboarding-derived parameters + Layer 3 exercise science
5. Internally, confidence is "low" — but the user doesn't see that label
6. Over days, the assessment gets more accurate as real data replaces onboarding estimates

**If onboarding was incomplete:**
- When user visits the recovery page, they're prompted to complete the recovery onboarding questions
- Recovery is not shown until onboarding is complete
- This ensures we always have at least the seed data for parameters

---

## 13. Today's Workout and Recovery

### Today's workout does NOT affect today's recovery

Recovery is a morning snapshot: "Where is your body RIGHT NOW, based on everything up to this morning?"

Today's workout impacts TOMORROW's recovery, not today's. This keeps the model clean:
- Recovery is computed once per day, after sleep is logged
- The cached assessment stays valid all day
- No need to recompute between sessions
- The user sees a stable recovery state throughout the day

If the user asks the AI during a conversation "can I train again tonight?" — the conversation LLM uses common sense ("you did heavy legs this morning — upper body would be a better choice tonight"). But this is the conversation being helpful, not the recovery engine formally updating.

---

## 14. Recovery and Morning Conversation

### Parked for v1

The recovery assessment does NOT currently influence what questions the pre-conversation engine asks. This can be added later as an enhancement — for example, if nightly pre-computation shows high acute load, the morning conversation could prioritize asking about soreness and fatigue.

For v1: recovery consumes data FROM conversations (via events). Conversations do not consume recovery output.

---

## 15. Schema

### Two collections

**RecoveryBaseline** — one document per user (persistent)
- Personal fingerprint parameters (deposit rate, debt tolerance, sleep sensitivity, etc.)
- Pre-computed context from nightly job (acute load per sub-account, chronic baseline, acute:chronic ratio, training phase, warnings, exercise mappings)
- Updated by nightly job
- Created during onboarding (initial parameters derived by LLM from onboarding answers)

**RecoveryAssessment** — one document per user per day
- Date
- Sub-account balances (0-100, trend, confidence)
- Bank state (full / moderate / low / depleted)
- Training phase label
- Key factors (3-5 most important signals)
- Active warnings
- Readiness recommendation
- Confidence level (high / medium / low)
- Narrative (the human-readable assessment)
- Data completeness score
- Active scenarios
- Input summary (what data was available vs estimated)
- Feedback rating (1-5 stars, nullable — user provides after viewing)

---

## 16. Summary of All Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Onboarding | Universal core + depth varies by training age | Captures fingerprint seed data without overwhelming beginners |
| Morning check-in | Push notification, voice or UI | Make sleep logging habitual |
| Sleep as gate | Recovery only runs after sleep is logged | Sleep is the heaviest weight factor |
| Missing data | Estimate + be transparent, never refuse | Users shouldn't be punished for gaps |
| Engine split | Nightly pre-computation + morning trigger | Separates what needs today's data from what doesn't |
| LLM calls | Two: nightly (partial) + morning (final) | Avoids one massive call, keeps morning call lighter |
| Personal parameters | LLM-interpreted from data | Not arithmetically quantifiable — needs pattern recognition |
| Parameter updates | Every 3-5 days via nightly job | Prevents day-to-day instability |
| Cold start defaults | LLM derives from onboarding answers | No hardcoded defaults — always personalized to what user told us |
| Training phase | Derived from volume trends by LLM | Body doesn't care about labels, responds to load pattern |
| Exercise mapping | LLM-derived, not stored initially | Handles any exercise, simple to implement |
| Balance computation | LLM as coach — judgment, not formula | Same approach a human coach uses |
| Multiple workouts/day | Recovery updates next morning | Consequences manifest over 24-48h, not hours |
| Today's workout | Does NOT affect today's recovery | Recovery is a morning snapshot, not a live meter |
| Recovery storage | RecoveryBaseline (per user) + RecoveryAssessment (per user per day) | Baseline is persistent, assessments are daily |
| Nightly job integration | Job 3 alongside memory refresh and pattern lifecycle | Same worker, same infrastructure |
| Patterns integration | Active patterns included in morning LLM context | Patterns and recovery inform each other |
| User disagreement | Star rating feedback, no override | Track satisfaction, don't let users game the system |
| Cold start UX | No visible difference — recovery shown from day 1 | Onboarding provides seed data, no calibration banner |
| Incomplete onboarding | Prompt to complete before showing recovery | Minimum data required for any assessment |
| Morning conversation influence | Parked for v1 | Can be added later without architecture changes |
| Latency/cost/offline | Don't care for now | Optimize later |
