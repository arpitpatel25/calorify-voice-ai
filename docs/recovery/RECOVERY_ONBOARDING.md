# Recovery Engine — Onboarding Flow

> **What this file is:** Defines what information must be gathered during onboarding to seed the recovery engine's personal fingerprint. This is part of the general app onboarding — not a separate recovery onboarding.
>
> **Key principle:** The onboarding is a voice conversation, not a form. The LLM conducts it naturally — adapting questions based on what the user says. If one answer covers multiple topics, the LLM skips the redundant questions. The goal is to gather the minimum necessary information to produce a recovery assessment from day one.

---

## Design Principles

### Modular, not scripted

The onboarding is NOT a fixed sequence of questions. It's a set of **topics** that need to be covered. The LLM decides the order, phrasing, and depth based on the conversation flow.

- If the user says "I'm a competitive marathon runner training 6 days a week for Boston in April" — that single sentence covers identity, level, frequency, training structure, and peak day. The LLM doesn't ask those separately.
- If the user says "I just started going to the gym" — the LLM knows to keep it simple, skip advanced topics like periodization, and use beginner defaults for uncovered parameters.
- If the user is talkative and shares a lot, fewer explicit questions are needed.
- If the user gives short answers, the LLM probes deeper on the critical topics.

### Every topic maps to a fingerprint parameter

Nothing is asked out of curiosity. Every piece of information directly seeds one or more personal recovery parameters. If a topic doesn't map to a parameter, it doesn't belong in the onboarding.

### The conversation should feel like meeting a knowledgeable training partner

Not a medical questionnaire. Not a form. The user should feel like they're talking to someone who understands training and is genuinely interested in how they train and recover.

---

## Topics to Cover

Three groups, in rough order. The LLM handles transitions naturally.

### Group 1: Identity — Who are you?

**Purpose:** Understand the person — their sport, level, experience, and training structure. This shapes every subsequent question and every fingerprint parameter.

**Topic 1.1 — What they do**

What the LLM needs to learn:
- Primary activity (gym/lifting, running, cycling, swimming, team sport, combat sport, mixed/triathlon, other)
- If gym: what kind (bodybuilding, powerlifting, CrossFit, general fitness)
- If running: what distances (sprints, 5K, half marathon, marathon, ultra)
- If sport: which sport
- If mixed: what's the mix

Seeds: sport category, sub-account mapping

Example natural questions:
- "Tell me about your training — what do you mainly do?"
- "Is that mostly strength work, cardio, or a mix?"
- "What does that look like — bodybuilding style, powerlifting, or more general?"

**Topic 1.2 — What level**

What the LLM needs to learn:
- How serious they are (casual/recreational, serious amateur, competitive, professional)
- How long they've been doing it consistently (months, years)
- Whether they follow a structured program or go by feel

Seeds: training_age, bank_strength, debt_tolerance

Example natural questions:
- "How long have you been doing this consistently?"
- "Do you follow a program or more go by feel?"
- "Is this competitive for you or more for fitness?"

**Topic 1.3 — Typical training week**

What the LLM needs to learn:
- How many days per week they train
- How they structure it (full body, split, discipline rotation)
- Rough intensity — do they push hard most sessions or vary
- How much volume (roughly)

Seeds: chronic load baseline, debt_tolerance, training phase prior

Example natural questions:
- "What does a typical week look like for you?"
- "How many days are you training right now?"
- "Do you usually push hard or keep some in reserve?"

**Branching logic:**
- If training age < 6 months → skip detailed structure questions, use beginner defaults
- If they describe a clear split (PPL, upper/lower) → captures training structure
- If they mention multiple disciplines → flag as multi-sport, capture each
- If they mention a coach or program → they likely follow periodization

### Group 2: Recovery Signals — How do you recover?

**Purpose:** Directly seed the recovery-specific fingerprint parameters. These questions only make sense AFTER we know who they are — because "how quickly do you bounce back" means different things for a beginner vs an elite.

**Topic 2.1 — Recovery speed**

What the LLM needs to learn:
- How long until they feel ready to train hard again after a hard session
- Whether they're a fast bouncer or slow recoverer

Seeds: deposit_rate, recovery_curve_shape

Example natural questions:
- "After a really hard session, how long until you feel ready to go hard again?"
- "Do you bounce back quick or does it take a couple of days?"

**Topic 2.2 — Sleep impact**

What the LLM needs to learn:
- Typical sleep duration
- Whether poor sleep noticeably affects their training

Seeds: sleep baseline, sleep_sensitivity

Example natural questions:
- "How much sleep do you typically get?"
- "If you have a bad night, does it noticeably affect your training the next day?"

**Topic 2.3 — Problem areas**

What the LLM needs to learn:
- Any current injuries, chronic issues, or areas of concern
- Whether specific body areas tend to stay sore or fatigued longer

Seeds: injury flags, affected sub-accounts, systemic_bleed_rate (indirectly)

Example natural questions:
- "Any injuries or areas that bother you right now?"
- "Are there areas that tend to stay sore longer than others for you?"

**Branching logic:**
- If beginner → expect they'll say everything gets sore (normal, use beginner defaults)
- If they mention a specific chronic issue (bad knee, shoulder problem) → flag as permanent injury modifier
- If they say "I rarely get sore" → signals advanced adaptation, adjust deposit_rate upward

### Group 3: Context — Where are you right now?

**Purpose:** Understand their current state and any special circumstances that affect recovery assessment from day one.

**Topic 3.1 — Current training phase**

What the LLM needs to learn:
- Are they currently pushing hard, maintaining, tapering, or coming back from a break
- Have they been consistent recently or sporadic

Seeds: training_phase, break detection

Example natural questions:
- "Are you in a hard training block right now, or more maintaining?"
- "Have you been consistent lately or have you had some time off?"

**Topic 3.2 — Upcoming events**

What the LLM needs to learn:
- Any competition, race, event, or goal with a target date
- How far away it is

Seeds: peak_day_target, readiness overlay activation

Example natural questions:
- "Are you preparing for anything coming up — a race, competition, or specific goal?"
- "When is that?"

**Topic 3.3 — Female-specific (if applicable)**

What the LLM needs to learn:
- Whether they want to track their menstrual cycle
- If yes: roughly where they are in their cycle

Seeds: menstrual phase modifier activation

Example natural question:
- "Do you want to track your menstrual cycle? It can affect energy and recovery — we can factor it in."

**Topic 3.4 — Life context (optional, captured if mentioned)**

What the LLM needs to learn:
- Any significant current stressors (work, life events)
- Not explicitly asked — but if mentioned, captured

Seeds: stress_sensitivity (initial data point)

**Branching logic:**
- If they mention returning from a break → trigger break detection, ask how long the break was
- If they mention an upcoming competition → capture date, activate peak day logic
- If female and interested in cycle tracking → ask when last period started

---

## Topic-to-Parameter Mapping

| Topic | What's Captured | Fingerprint Parameter(s) Seeded |
|---|---|---|
| 1.1 What they do | Sport/activity type | Sport category, sub-account mapping |
| 1.2 What level | Experience, seriousness, training age | training_age, bank_strength |
| 1.3 Typical week | Frequency, structure, intensity | Chronic load baseline, debt_tolerance |
| 2.1 Recovery speed | Bounce-back time | deposit_rate, recovery_curve_shape |
| 2.2 Sleep impact | Sleep hours, sensitivity | Sleep baseline, sleep_sensitivity |
| 2.3 Problem areas | Injuries, chronic soreness | Injury flags, systemic_bleed_rate |
| 3.1 Current phase | Hard block / maintaining / break | training_phase, break_detected |
| 3.2 Upcoming events | Competition date | peak_day_target |
| 3.3 Menstrual cycle | Tracking interest, current phase | menstrual_phase_modifier |
| 3.4 Life context | Current stressors | stress_sensitivity |

---

## What Happens After Onboarding

1. The LLM interprets all answers and assigns initial fingerprint parameter values
2. These are stored in `RecoveryEngineBaseline.fingerprint` with `confidence: "cold_start"`
3. Raw onboarding answers are also stored in `RecoveryEngineBaseline.onboarding_answers` for reference
4. `onboarding_complete` is set to `true`
5. The next morning after onboarding, when sleep is logged, the first recovery assessment is produced

---

## Incomplete Onboarding

If the user abandons onboarding or skips recovery questions:
- `onboarding_complete` remains `false`
- When they visit the recovery page, they're prompted to complete it
- Recovery assessments are NOT produced until onboarding is complete
- This ensures we always have minimum seed data for the fingerprint

**Minimum viable onboarding (absolute minimum to produce any assessment):**
- What they do (sport/activity)
- How long they've been doing it
- How many days per week
- How much they typically sleep

With just these four, the LLM can assign reasonable defaults for everything else. But the full onboarding produces significantly better initial parameters.

---

## What This Does NOT Cover

- The general app onboarding (name, age, goals, etc.) — that's a separate flow
- Nutrition onboarding (protein targets, dietary preferences) — separate
- The exact voice prompt/system prompt for the LLM conducting the onboarding — that's implementation detail for when we code it

This document defines WHAT needs to be captured and WHY. The HOW (exact prompts, conversation flow code) comes during implementation.
