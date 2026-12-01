# Expected Output — Arjun Persona Test

## Test Conditions
- 2nd call of the day (morning call already completed)
- Morning call covered: sleep, nutrition (breakfast), caffeine, injury, supplements
- Today's events logged: breakfast (8:30 AM), coffee (8:00 AM), sleep (last night)
- Active injury: right knee, recovering, pain 2/10
- Active pattern: "Late dinner → poor sleep" (monitoring, no trigger)
- 3 recent mentions: cold showers (day 2), knee injury (day 8→1), lower body plan (day 1)

## Time-Dependent Gates (IST)
These intents ONLY appear if the current time has passed the gate:

| Intent | Time Gate (IST) |
|--------|----------------|
| nutrition/lunch | 2:00 PM (usual 1:00 PM + 60 min) |
| nutrition/dinner | 8:30 PM (usual 7:30 PM + 60 min) |
| nutrition/snacks | 6:00 PM |
| training/rest_day | 5:00 PM (on days with no template) |
| alcohol/alcohol_intake | 5:00 PM (only on fri/sat) |
| caffeine/afternoon | 2:00 PM |
| supplements/morning | 10:00 AM |

## Phase 1a — Module Gap Detection (deterministic)

### Always expected (after 2 PM IST):
- **nutrition/lunch** — HIGH — "Past usual lunch time and not logged"
- **caffeine/afternoon_caffeine** — MEDIUM — "Afternoon caffeine habit active but not logged, past 2pm"
- **supplements/morning_supplements** — MEDIUM — "Morning supplements not logged: Creatine, Multivitamin"

### Expected after 5 PM IST:
- **training/rest_day_confirmation** — LOW — "No training template for [day], but user has templates for other days"
- **alcohol/alcohol_intake** — LOW — only on Friday/Saturday, "Typical drinking day in the evening, not logged"

### Expected after 8:30 PM IST:
- **nutrition/dinner** — HIGH — "Past usual dinner time and not logged"

### NOT expected (and why):
- nutrition/breakfast — already logged today
- caffeine/morning — already logged today
- sleep/last_night — only on first call (this is call #2)
- sleep/nap — naps_frequently is False
- nutrition/pre_workout — no training today
- nutrition/post_workout — no recent workout
- nutrition/snacks — only after 6 PM + low calorie check
- supplements/post_workout (whey) — timing is "post_workout", no training

## Phase 1b — Pattern Tracking (LLM-dependent)

**Expected: 0 intents**
- Pattern "Late dinner → poor sleep" is in monitoring/watching_for_trigger state
- No dinner logged today → no trigger detected
- LLM should see nothing to surface

*Possible LLM deviation: proactive "dinner timing" warning — would be LLM judgment, not code-enforced*

## Phase 2 — Situational Module Check (mixed code + LLM)

### Deterministic (code-driven):
- **hunger_satiety/hunger_baseline** — LOW — "Establishing hunger/satiety baseline — fewer than 2 events recorded"
  - Only 1 hunger event total (day 6). Phase 1 of hunger logic: < 2 events → ask baseline

### Deterministic triggers that feed into LLM decisions:
- **recovery** — Trigger: "trained yesterday (Upper Body, RPE 7)" → days_since_training == 1
  - RPE 7 < 8 → MEDIUM priority (not HIGH)
  - LLM decides final question text, but the trigger + priority are code-enforced
  - Expected: recovery_checkin at MEDIUM, possibly recovery_action at LOW

- **injury** — SHOULD BE SKIPPED
  - Latest status: "recovering", pain 2/10
  - Already asked & answered in today's morning call (topics_discussed includes "injury")
  - If injury intent appears → bug in "already asked today" check

### LLM-dependent (may or may not appear):
- **mental_state** — Trigger exists: last mood was "stressed" (day 5)
  - If LLM agrees to ask → priority HIGH (negative follow-up)
  - If LLM skips (stale trigger, 5 days old) → no intent
- **energy** — No strong trigger. No training today, no post-training override.
  - LLM decides. Likely skip.
- **body_composition** — Last weigh-in 2 days ago, interval 10 days. **SKIP**
- **illness** — No illness events. **SKIP**

## Phase 3 — Memory Follow-ups (LLM-dependent)

### Strong candidates (expect LLM to flag):
1. **"Trying cold showers for recovery"** — mentioned day 2, count 1, active experiment
   - Strong: active experiment, only mentioned once, recent
2. **"Thinking about trying lower body again tomorrow"** — mentioned day 1, "tomorrow" = today
   - Strong: time-sensitive plan for today

### Weaker candidate:
3. **"Knee injury from squats"** — mentioned day 8→1, count 5
   - Already discussed in morning call. LLM may skip as redundant.

**Expected: 2-3 follow-up intents**

## Phase 4 — Priority Modifiers (deterministic)

### Rule 4 — 2nd call demotion (THE KEY RULE):
call_sequence = 2, so topics_discussed_today modules get demoted to LOW:
- topics_discussed_today = ["sleep", "nutrition", "caffeine", "injury", "supplements"]

| Intent | Original Priority | After Rule 4 | Why |
|--------|------------------|-------------|-----|
| nutrition/lunch | HIGH | **LOW** | "nutrition" in topics_discussed |
| nutrition/dinner | HIGH | **LOW** | "nutrition" in topics_discussed |
| caffeine/afternoon | MEDIUM | **LOW** | "caffeine" in topics_discussed |
| supplements/morning | MEDIUM | **LOW** | "supplements" in topics_discussed |
| training/rest_day | LOW | LOW | stays LOW (not in topics) |
| hunger_satiety/baseline | LOW | LOW | stays LOW (not in topics) |
| recovery/checkin | MEDIUM | **MEDIUM** | "recovery" NOT in topics — survives! |
| mental_state | HIGH | **HIGH** | "mental_state" NOT in topics — survives! |
| memory follow-ups | varies | varies | depends on module |

### Rule 1 — Active injury:
- Injury is "recovering" → active_injury present
- Training EVENT_GAP intents → downgrade to LOW (training/rest_day already LOW)
- No injury intents to upgrade (injury was skipped)

### Final expected ranking (highest first):
1. mental_state (HIGH) — if LLM agrees
2. recovery/checkin (MEDIUM) — code-driven trigger
3. All the LOWs: nutrition/lunch, nutrition/dinner*, caffeine, supplements, training/rest_day*, hunger_satiety, recovery/action, memory follow-ups

*dinner and training only if time gate passed

## Known Bugs to Watch
1. `data_history_depth: "new" (0 days)` — should be ~14 days based on seed data
2. `shared_context.py:310` — naive/aware datetime error in time_since_last (logged as warning)
3. Event summary times show UTC not IST (e.g., "Breakfast logged at 3:00am" = 8:30 AM IST)
