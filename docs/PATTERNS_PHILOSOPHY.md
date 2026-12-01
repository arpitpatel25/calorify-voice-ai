# Patterns — Philosophy, Purpose & Vision

> **What this file is:** The non-technical foundation for the Patterns feature. It describes WHY patterns exist, what they aim to achieve for the user, how they should be surfaced, and what success looks like. Anyone building anything related to patterns — UI, backend, prompts, conversations — should read this first to understand the intent behind the feature.
>
> **This is NOT a technical document.** For schemas, see `04_PATTERN_SCHEMAS.md`. For implementation, see the pipeline code. This document is about product philosophy and user experience intent.

---

## What Is a Pattern?

A pattern is a personal behavioral correlation discovered from the user's own data. It connects something the user did (or experienced) with an outcome that followed.

Examples:
- "Eating dinner after 9pm leads to poor sleep" (negative, actionable)
- "Morning caffeine before training leads to better performance" (positive, reinforceable)
- "Energy drops during luteal phase" (cyclical, awareness-only)
- "Hard training + poor sleep leads to low energy the next day" (multi-step, partially actionable)
- "Consistent protein above 140g correlates with strength progression" (positive, long-term)

Patterns are not generic health advice. They are specific to the individual user, discovered from their logged data, and validated over time through repeated observation.

---

## Why Patterns Exist

### The End Goal

The ultimate purpose of patterns is to **improve the user's training and recovery over time.**

Training is the center of the product. Recovery enables better training. Everything else — sleep, nutrition, caffeine, stress, menstrual cycle — affects training and recovery either directly or indirectly.

Patterns connect these dots for the user in ways they wouldn't figure out on their own:
- A lifter doesn't realize their bench stalls every time their protein drops below 130g
- A runner doesn't notice their pace suffers the day after alcohol
- A female athlete doesn't see that her volume naturally drops 20% during her luteal phase — and that's normal, not a failure

When patterns work, two things happen:
1. **Negative patterns occur less frequently** — the user changes behavior because they understand the consequences
2. **Positive patterns occur more frequently** — the user reinforces habits that improve their outcomes

That's the success metric. Not "we discovered 20 patterns." It's "the user's training and recovery improved because they understood themselves better."

### Why This Matters for Our Product

Other apps show you WHAT happened. Whoop says your HRV dropped. Hevy says your bench didn't go up. MyFitnessPal says you ate 2000 calories.

None of them tell you WHY. None of them connect late dinner to poor sleep to low energy to a bad training session to slower recovery. We do. That's our core differentiator.

Patterns are the reason users keep logging. The loop is: **track → discover → learn → change → track more.** Every new pattern is a personal revelation. Every confirmed pattern builds trust in the product. Every behavior change driven by a pattern is tangible proof the app is working.

---

## How Patterns Work (From the User's Perspective)

The user doesn't need to understand the technical lifecycle. From their perspective:

### 1. The App Learns About Them

The more they log — workouts, meals, sleep, energy, how they feel — the more data the system has. Over time, the system starts noticing correlations in their behavior and outcomes. The user doesn't do anything special for this to happen. They just keep having their daily voice conversations.

### 2. Patterns Appear

At some point, the system surfaces a pattern: "We've noticed that eating dinner after 9pm tends to affect your sleep. This has happened 3 times so far — we're keeping an eye on it."

This isn't a notification or an alert. It shows up naturally — during a conversation when relevant, or as a card on the home screen after a trigger occurs. It's informational, not prescriptive.

### 3. Patterns Get Confirmed (or Don't)

Over weeks and months, the system tracks each pattern's occurrences. Some patterns hold up consistently — they're confirmed. Others don't — they're invalidated and quietly retired. The user sees confidence grow: "This has held true 8 out of 10 times."

The user naturally starts trusting confirmed patterns because they're built from their own data, not generic advice.

### 4. The User Changes (or Doesn't)

For negative patterns: the user starts thinking twice before eating late, or makes sure to sleep well after hard training. The app didn't tell them to change — they chose to, because they saw the evidence.

For positive patterns: the user reinforces good habits — morning caffeine, consistent protein, stretching after leg day — because they can see the measurable benefit.

For awareness-only patterns (menstrual cycle, seasonal changes): the user stops fighting their body. Knowing that energy dips during the luteal phase isn't actionable in the traditional sense, but it's liberating. It's permission to have a lighter training week without guilt.

### 5. The Pattern Stops Triggering

For negative patterns, this is the ultimate success. The user changed their behavior and the pattern stops occurring. The app doesn't need to celebrate — the user knows why their sleep improved or why their training is more consistent. The pattern fades into the library as a confirmed-but-dormant insight.

---

## When and How to Surface Patterns

### Core Principle

**Make users aware of what they did and what consequences followed.** That's it. Not coaching. Not nagging. Not prescribing. Just awareness, grounded in their own data.

### Surfacing Moments

**After a trigger occurs (active tracking):**
The trigger has happened — the user ate late, had caffeine at 5pm, trained hard without adequate sleep. The pattern card appears on the home screen or is mentioned during the next conversation.

The tone is observational: "Eating late has affected your sleep 6 out of 9 times."

One sentence. No lecture. The user gets it.

**After the outcome resolves:**
The next day, the system knows if the predicted outcome happened. If it did: "Late dinner at 10pm → slept 5.5h. This has held true 7 of 10 times." If it didn't: "Late dinner at 10pm → slept 7.5h. Pattern broken this time."

This is the learning moment. The user sees the result and connects it to their behavior.

**For confirmed patterns with high confidence:**
When the system is highly confident in a pattern and it gets triggered, the surfacing can include the pattern's historical context: "The last 8 times you ate after 9pm, your sleep dropped. The 2 times you avoided screens afterward, you slept fine."

This isn't a suggestion to avoid screens — it's an observation from the user's own history. The user decides what to do with it.

### What NOT to Do

- **Never nag.** "It's 8:30pm and you haven't eaten yet — don't wait until 9!" is a terrible experience. The app is a tracker, not a parent.
- **Never prescribe.** "Take melatonin" or "do 20 minutes of stretching" — unless the user has done this before and it worked. Suggestions must come from the user's own data, not generic health advice.
- **Never create anxiety.** "Your recovery is at risk because you ate late" adds stress, not value. Frame everything as observation, not warning.
- **Never force engagement.** If the user doesn't tap the pattern card, that's fine. The awareness happens passively over time through repeated surfacing.

---

## Changing Outcomes Mid-Pattern

For multi-step patterns where the outcome hasn't happened yet, there's an opportunity to change the result.

Example: "Hard training → poor sleep → low energy → skipped session"

If the user just finished hard training (step 1), the system knows from historical data that poor sleep might follow (step 2). If the system also knows from the user's own history that the 3 times they slept 7+ hours after hard training, their energy was fine the next day — that's worth surfacing.

Not as "you should sleep more tonight" — but as "the times you slept well after hard sessions, your energy was fine the next day." The user draws their own conclusion.

This is the most powerful version of patterns: not just predicting what will happen, but showing the user what has historically changed the outcome. Over time, the supporting evidence for each pattern naturally captures these interventions — "pattern confirmed when user did nothing, pattern broken when user slept early" — and the system gets smarter about what to surface.

---

## Pattern Types & Comprehensive Examples

The system discovers four types of patterns. Each behaves differently, surfaces differently, and serves different purposes. The examples below cover a wide range of real scenarios across different modules, for different types of athletes.

All examples center on the same principle: **training and recovery are the end goals.** Every pattern, regardless of which modules it involves, ultimately connects back to how the user trains and recovers.

### Type 1: Simple Direct (A → B)

A single trigger leads to a single outcome. The most common and easiest to understand.

**Negative — Nutrition → Sleep:**
"Eating dinner after 9pm leads to poor sleep."
- Trigger: Dinner logged after 9pm (nutrition event with late meal_time)
- Outcome: Sleep duration < 6.5h or sleep quality < 6/10 that night
- Why it matters for training: Poor sleep → lower energy → worse training session next day
- Typical delay: Same night
- Surfacing: "Eating late has affected your sleep 6 out of 9 times."
- What the user can do: Nothing about tonight (trigger already happened). But knowing this, next time they might eat earlier. Or if they can't — they know to expect a rough night and maybe plan a lighter session tomorrow.

**Negative — Caffeine → Sleep:**
"Caffeine after 4pm disrupts your sleep."
- Trigger: Caffeine event with time_consumed after 4pm
- Outcome: Sleep disruption, longer time to fall asleep, or reduced duration
- Why it matters: Sleep quality directly affects next-day training performance
- This is a frequent pattern for many users. The end goal is that the user stops having late caffeine entirely. For occasional triggers, the awareness alone helps — they won't blame their "bad sleep" on the mattress when it was the 5pm espresso.

**Negative — Alcohol → Recovery:**
"Alcohol consumption leads to poor recovery and lower next-day performance."
- Trigger: Alcohol event (2+ standard drinks)
- Outcome: Next-day energy < 5/10, training RPE feels higher than usual, possible skipped session
- Why it matters: Directly impacts training quality and consistency
- This is an occasional pattern — most people drink sometimes. The goal isn't to stop drinking entirely. The goal is that when the user does drink, they're aware of the consequence and plan accordingly — maybe schedule a rest day or lighter session the next day.

**Negative — Training → Injury risk:**
"Training heavy shoulders within 48h of a shoulder soreness report leads to increased pain."
- Trigger: Training event targeting shoulders when recovery checkin showed shoulder soreness > 5/10 within last 48h
- Outcome: Next injury event or recovery checkin showing pain level increased
- Why it matters: Prevents injury escalation. The user pushed through soreness and it got worse.
- Surfacing: "The last 3 times you trained shoulders while sore, the pain increased. Consider waiting another day."

**Positive — Sleep → Training:**
"You hit PRs more often on days you slept 7+ hours."
- Trigger: Sleep event with duration >= 7h
- Outcome: Training event with new PR or performance_quality = "great"
- Why it matters: Reinforces the importance of sleep for performance
- Surfacing: "Your best training days follow 7+ hour sleep nights. This has held true 8 out of 11 times."

**Positive — Nutrition → Training:**
"Sessions where you ate a meal 2-3 hours before training have higher volume."
- Trigger: Nutrition event 2-3h before training event
- Outcome: Training session volume above baseline
- Why it matters: Shows the user that meal timing matters for their performance
- This is subtle — most people know eating before training helps, but seeing their own data ("your volume is 15% higher with a pre-workout meal") makes it personal and convincing.

**Positive — Caffeine → Training:**
"Morning caffeine before training correlates with higher energy and better performance quality."
- Trigger: Caffeine event in the morning, training event that follows
- Outcome: Training event with higher energy feel, better performance_quality
- Surfacing: "Your morning coffee routine is working — sessions after caffeine have 20% higher self-rated performance."

**Positive — Supplements → Recovery:**
"Consistent creatine supplementation correlates with lower post-training soreness."
- Trigger: Supplement events showing creatine taken consistently (7+ consecutive days)
- Outcome: Recovery checkin soreness levels lower than during non-supplementation periods
- This is a long-term correlation that the user might not notice day-to-day but becomes visible over weeks.

**Positive — Recovery → Training:**
"Active recovery days (stretching, foam rolling) lead to better next-session performance."
- Trigger: Recovery action event (stretching or foam rolling)
- Outcome: Next training session RPE lower, performance_quality better
- Surfacing: "The 5 times you did active recovery after leg day, your next session RPE averaged 6. Without it, RPE averaged 8."

### Type 2: Multi-Day Sequence (A → B → C → D)

A chain of events that cascades across multiple days. These are the most complex and often the most impactful — because by the time the user notices the problem, it started days ago.

**Negative — Overtraining cascade:**
"High volume training → inadequate sleep → low energy → poor performance → more volume to compensate → deeper fatigue"
- Day 1: Training event with very high volume (>120% of baseline) or RPE 9-10
- Day 1-2: Sleep event with duration < 6h (body too stimulated to sleep well)
- Day 2: Energy event < 4/10
- Day 2-3: Training event with performance_quality "poor" or significantly lower volume
- Why it matters: This is the overtraining spiral. The user trains hard, can't sleep, feels terrible, trains harder to "make up for it," and digs a deeper hole.
- Mid-pattern intervention: After step 1 (hard training), surface: "Last 3 times you trained this hard, your sleep suffered. The times you prioritized sleep after big sessions, your next workout was strong."
- The goal isn't to prevent hard training — it's to make the user aware that hard training requires extra recovery attention.

**Negative — Stress cascade:**
"Work stress → poor sleep → low energy → skipped sessions → more stress about fitness"
- Day 1: Contextual event (work_stress, severity > 7/10) or mental state event (stress > 7/10)
- Day 1-2: Sleep quality drops
- Day 2-3: Energy below baseline
- Day 3-5: Training sessions skipped or reduced
- Why it matters: External stress bleeds into training. The user doesn't connect "I'm stressed about a deadline" with "I skipped 3 sessions this week."
- Surfacing: "During high-stress periods, your training drops. This has happened 3 times in the last 2 months. The times you trained anyway (even light sessions), your stress levels improved afterward."
- This is awareness-only in terms of the stress itself, but the insight that training actually HELPS stress is actionable.

**Negative — Weekend alcohol cascade:**
"Friday drinks → poor Saturday sleep → low Sunday energy → skipped Monday training"
- Day 1 (Friday): Alcohol event (3+ drinks)
- Day 1-2 (Friday night): Sleep event with poor quality, hangover effects
- Day 2 (Saturday/Sunday): Energy < 5/10, recovery checkin shows fatigue
- Day 3 (Monday): Training skipped or significantly reduced
- Why it matters: One night out can derail 2-3 days of training. The user might not connect their missed Monday session with Friday's drinks.
- This is occasional — the goal isn't "never drink." It's "when you drink, plan for a lighter start to the next week."

**Positive — Recovery protocol sequence:**
"Hard training → immediate protein + stretching → good sleep → strong next session"
- Day 1: High-volume training event
- Day 1 (post): Nutrition event (high protein within 2h) + Recovery action (stretching)
- Day 1 night: Sleep event with good quality
- Day 2-3: Next training session with normal or above-average performance
- Why it matters: Shows the user that their post-workout routine actually works
- Surfacing: "When you do protein + stretching after hard sessions and sleep well, your next workout is consistently strong. 7 out of 8 times."

**Positive — Deload benefit:**
"After a light training week, the following week shows PRs or volume jumps."
- Week 1: Training events show reduced volume (60-70% of baseline)
- Week 2: Training events show above-baseline performance, new PRs
- Why it matters: Many serious lifters resist deloads. Seeing that their OWN data shows deloads work is powerful evidence.

### Type 3: Cyclical

Recurring patterns tied to biological or calendar cycles. The user can't prevent the cycle, but they can adapt to it.

**Menstrual cycle — Energy dip during luteal phase:**
"Your energy and training volume naturally drop during the luteal phase."
- Phase: Luteal (typically cycle days 15-28)
- Pattern: Energy events average 2 points lower, training volume drops ~20%
- Why it matters: Many female athletes feel guilty about "underperforming" during their luteal phase. This pattern tells them it's normal and biological — not a lack of discipline.
- Surfacing: "You're in your luteal phase. Your energy typically dips during this time — it's happened the last 4 cycles. Your volume usually drops about 20%, which is normal."
- This isn't actionable in the "change your behavior" sense. It's actionable in the "adjust your expectations and plan accordingly" sense. Maybe schedule heavier sessions during follicular phase and lighter sessions during luteal.

**Menstrual cycle — Strength peak during follicular phase:**
"Your strength peaks during the follicular phase — this is when PRs happen."
- Phase: Follicular (typically cycle days 1-14)
- Pattern: Training events show higher weights, better performance_quality, more PRs
- Why it matters: The user can plan their hardest training blocks around this phase.
- Positive framing: "Your follicular phase is your power window. 6 of your last 8 PRs happened during this phase."

**Menstrual cycle — Increased soreness during luteal phase:**
"Recovery takes longer during your luteal phase."
- Phase: Luteal
- Pattern: Recovery checkin shows higher soreness, longer time-to-ready between sessions
- Surfacing: "Your recovery is typically slower during luteal phase. Consider an extra rest day between sessions."

**Weekly cycle — Monday performance:**
"Your Monday sessions are consistently your strongest."
- Cycle: Weekly
- Pattern: Monday training events show higher volume, lower RPE, better performance_quality
- Why it matters: Likely because of weekend rest. The user can schedule their most important sessions on Mondays.
- Surfacing: "Monday is your strongest training day — probably because of weekend recovery. Consider putting your hardest sessions here."

**Weekly cycle — Wednesday energy dip:**
"Your energy tends to dip mid-week."
- Cycle: Weekly
- Pattern: Wednesday energy events consistently below baseline
- Why it matters: Could correlate with work stress peaking mid-week, cumulative training fatigue, or sleep debt building up
- Awareness-only — but if the user notices this, they might schedule a lighter session or rest day on Wednesdays.

### Type 4: Long-Term Trend

Gradual shifts over weeks that the user doesn't notice day-to-day but become visible in aggregate.

**Positive — Progressive overload is working:**
"Your bench press weight has increased 12% over 6 weeks."
- Metric: Bench press working weight (from strength_data exercises)
- Direction: Increasing
- Rate: Gradual (~2% per week)
- Why it matters: Confirmation that the user's program is working. Powerful motivation.
- Surfacing: "Your bench has gone from 45kg to 50kg in 6 weeks. Whatever you're doing is working."

**Negative — Training volume declining:**
"Your weekly training volume has dropped 25% over the last 3 weeks."
- Metric: Total weekly volume (sets × reps × weight)
- Direction: Decreasing
- Why it matters: Could indicate overtraining, loss of motivation, external stress, or injury avoidance. The system flags it so the user can address the cause.
- Surfacing: "Your weekly volume has dropped from 12,000kg to 9,000kg over 3 weeks." No judgment — just the data. The user decides if it's intentional (planned deload) or a problem.

**Positive — Sleep consistency improving:**
"Your sleep duration has stabilized around 7.5h over the last month."
- Metric: Sleep duration
- Direction: Stabilizing (was fluctuating between 5-8h, now consistently 7-7.5h)
- Why it matters: Sleep consistency matters as much as duration. This trend confirms their sleep habits are solidifying.

**Negative — Protein intake declining:**
"Your daily protein has dropped from 150g to 110g over 4 weeks."
- Metric: Daily protein intake (from nutrition events)
- Direction: Decreasing
- Why it matters: Could explain why strength progression stalled. Connects nutrition trend to training trend.
- Surfacing: "Your protein has dropped to 110g/day from 150g. During the same period, your bench progress slowed."

**Positive — Recovery time improving:**
"Your recovery time between sessions has shortened over 2 months."
- Metric: Time-to-ready after similar-intensity sessions
- Direction: Decreasing (faster recovery)
- Why it matters: Sign of improved fitness and adaptation. The user is getting stronger.

**Negative — Increasing reliance on caffeine:**
"Your caffeine intake has gradually increased from 1 to 3 cups per day over 6 weeks."
- Metric: Daily caffeine count
- Direction: Increasing
- Why it matters: Could indicate building tolerance, increasing fatigue, or stress. Might correlate with declining sleep quality.
- The system can connect this: "Your caffeine intake has gone up while your sleep quality has gone down. These might be related."

---

## Triggers and Consequences: What We Can and Can't Change

### The Core Distinction

When a pattern triggers, the trigger has already happened. We can't undo it. But depending on the pattern type, there are different things we can do:

**For frequent negative patterns (e.g., daily caffeine timing):**
The end goal is that the trigger stops happening. The user internalizes "no caffeine after 4pm" and the pattern becomes dormant. This happens through repeated surfacing — not nagging, but consistent awareness. After seeing "late caffeine → poor sleep" confirmed 10 times, the user simply stops doing it.

**For occasional negative patterns (e.g., Friday night drinks):**
The trigger will keep happening — that's human life. The goal isn't elimination. The goal is **consequence management.** "You drank last night. The last 4 times this happened, you skipped Monday training. The time you did a light session on Sunday instead of skipping, your Monday was normal." The user can't un-drink the alcohol. But they can choose to do a light session instead of skipping entirely.

**For multi-step patterns where we're mid-cascade:**
This is the most interesting case. The trigger happened (hard training), step 2 hasn't happened yet (poor sleep). We surface: "Last 3 times you trained this hard, your sleep suffered. The times you prioritized recovery — early bedtime, no screens — your sleep was fine." The user has a window to change the outcome. This is where patterns move from passive awareness to active intervention.

**For cyclical patterns:**
The trigger can't be prevented (luteal phase, weekly rhythm). The goal is adaptation: "You're entering your luteal phase. Your training volume typically drops 20%. Plan accordingly — maybe schedule your heavy squats for next week." The user doesn't fight the cycle — they work with it.

**For positive patterns:**
No consequence management needed. Just reinforcement: "Keep doing this — it's working." The surfacing is celebratory, not cautionary. "Your morning coffee + training routine has been consistent for 3 weeks and your performance is up 10%."

### What Happens When the User Changes the Outcome

When a user follows a suggestion (or independently changes something) and the outcome improves, the system captures this in the pattern's evidence. Over time, this builds a **personal countermeasure library:**

- "Late dinner → poor sleep (80% of the time). But when you avoided screens after eating late, you slept fine (2 of 3 times)."
- "High stress → skipped sessions (70%). But when you did a light session instead of skipping, the next day was normal (3 of 4 times)."
- "Hard leg day → 48h recovery. But when you foam rolled after, recovery was 36h (4 of 5 times)."

The system doesn't prescribe these countermeasures. It observes them from the user's own behavior and reports them back. The user experimented naturally (some days they stretched, some they didn't) and the system noticed the difference.

---

## Positive vs Negative Patterns

Patterns are not all warnings. Some are encouragement:

**Negative patterns** (things that hurt training/recovery):
- Late dinner → poor sleep
- Late caffeine → sleep disruption
- Skipping breakfast → low energy during training
- High stress weeks → reduced training volume
- Alcohol → next-day performance drop
- Training while sore → injury escalation
- Overtraining → fatigue spiral

**Positive patterns** (things that help training/recovery):
- Consistent protein above target → strength progression
- Morning training sessions → higher performance quality
- Post-workout stretching → faster recovery
- 7+ hours sleep → PR likelihood increases
- Pre-workout meal → higher session volume
- Active recovery days → better next-session performance
- Deload weeks → subsequent strength gains
- Creatine consistency → lower post-training soreness
- Training during follicular phase → peak performance

Positive patterns matter just as much as negative ones. They tell the user "keep doing this — it's working." Reinforcing good behavior is as valuable as warning about bad behavior. And it keeps the app from feeling like a constant critic.

---

## The Library

Beyond active, real-time surfacing, users should be able to browse all their discovered patterns in one place. This is the "what has my body taught me over time" view.

Patterns grouped by confidence level:
- **Confirmed** — the user's personal playbook. Proven correlations.
- **Emerging** — building evidence. Worth watching.
- **Observing** — early signals. Might not hold up.
- **Invalidated** — patterns that were tracked but didn't hold. Hidden by default, accessible for transparency.

Each pattern shows its track record: how many times detected, confirmed, broken. The full evidence timeline. What the user did, what happened. This is the deep-dive for the curious user who wants to understand themselves.

The library grows over time. A user who has been tracking for 6 months has a rich, personal health playbook that no other app can replicate — because it's built entirely from their own data.

---

## What Success Looks Like

For the user:
- They understand what affects their training and recovery
- Negative patterns trigger less often over time
- Positive patterns are reinforced and happen more consistently
- They feel like the app genuinely understands them — not generic advice, but personal insights
- They log more because each conversation might reveal something new about themselves

For the product:
- Users who engage with patterns log more consistently (the discovery loop)
- Pattern-driven behavior change is measurable (reduced frequency of negative triggers)
- The feature creates a moat — the longer someone uses the app, the richer their pattern library becomes, making it harder to switch to a competitor
- Patterns are the "aha moment" that drives word-of-mouth: "this app told me something about myself I never realized"

---

## Summary

Patterns are not a feature. They're the core value proposition. Every other module — nutrition, sleep, caffeine, energy, recovery, mental state — exists to feed the pattern engine. The voice interface exists to make logging effortless so users generate enough data for patterns to emerge. The entire product is built around this loop:

**Log → Discover → Learn → Change → Log more.**

Everything we build in the UI, the conversations, the notifications, the dashboard — should serve this loop.
