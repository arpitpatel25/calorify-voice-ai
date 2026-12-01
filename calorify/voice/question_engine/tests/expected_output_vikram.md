# Expected Output — Vikram Persona Test (Scenario 1)

## Test Conditions
- **1st call of the day** (no conversations today)
- Time: ~11 AM IST (Saturday)
- Mode: standard (not workout mode — AM cycling already done)
- Today's events logged: NONE (cycling done but not logged, post-ride meal eaten but not logged)
- No active injuries, no illness
- 2 active patterns: under-fueling→energy crash (multi_day_sequence), hard intervals→sleep disruption (simple_direct)
- 4 recent mentions: under-fueling (Day 9), sports massage (Day 5), race volume (Day 2), adjust volume (Day 7)
- User: Vikram, triathlete, timezone Asia/Kolkata
- Last conversation: yesterday PM (6:15 PM IST)

## Shared Context Key Values
- `call_sequence`: 1 (no conversations today)
- `is_first_call_today`: True
- `topics_discussed_today`: [] (empty — no conversations today)
- `time_session.hour`: ~11 (depends on when test runs, but we target ~11 AM IST)
- `time_session.day_name`: "Saturday"
- `health_status.active_injury`: None
- `health_status.active_illness`: None

## Time-Dependent Gates (IST)

| Intent | Time Gate (IST) | Status at 11 AM |
|--------|----------------|-----------------|
| sleep/last_night | First call only | **PASSES** (is_first_call_today=True) |
| nutrition/breakfast | 5:45 AM + 60 min = 6:45 AM | **PASSES** |
| nutrition/lunch | 12:30 PM + 60 min = 1:30 PM | FAILS at 11 AM |
| nutrition/dinner | 7:00 PM + 60 min = 8:00 PM | FAILS at 11 AM |
| nutrition/pre_workout | Any time if training expected | **PASSES** (cycling template today at 6:30 AM) |
| nutrition/post_workout | 60 min after workout end | DEPENDS (no training event logged) |
| caffeine/morning | 5:45 AM + 60 min = 6:45 AM | **PASSES** |
| caffeine/afternoon | 2:00 PM | FAILS at 11 AM |
| supplements/morning | 10:00 AM | **PASSES** |
| supplements/post_workout | Only if training logged | FAILS (no training event today) |
| supplements/evening | 5:00 PM | FAILS at 11 AM |
| training/saturday AM | 6:30 AM + 120 min = 8:30 AM | **PASSES** |
| training/saturday PM | 5:00 PM + 120 min = 7:00 PM | FAILS at 11 AM |
| alcohol | drinks_alcohol=False | **ALWAYS SKIP** |

## Phase 1a — Module Gap Detection (deterministic)

### Expected intents:

1. **sleep/last_night** — CRITICAL — "Last night's sleep not logged, first call of the day"
   - First call = True, no sleep event today
   - Memory hint: "8h" (baselines.duration_usual = 8.0)
   - Framing: CONFIRMATION (user has baseline + not "new")

2. **nutrition/breakfast** — HIGH — "Past usual breakfast time and not logged"
   - Time gate: 6:45 AM IST → passed at 11 AM
   - No nutrition events today at all
   - Memory hint: "Oats with banana and honey" (most frequent template)

3. **caffeine/morning_caffeine** — MEDIUM — "Morning caffeine habit active but not logged"
   - Time gate: 6:45 AM → passed at 11 AM
   - No caffeine events today
   - Memory hint: "espresso" (frequency 14/14)

4. **supplements/morning_supplements** — MEDIUM — "Morning supplements not logged"
   - Time gate: 10:00 AM → passed at 11 AM
   - No supplement events today
   - Items: Creatine, Multivitamin, Fish Oil, Electrolytes

5. **training/saturday_am** — HIGH — "Saturday AM Cycling — Long Ride template not matched"
   - Time gate: 6:30 AM + 2h = 8:30 AM → passed at 11 AM
   - No training events today
   - Template: "Cycling — Long Ride", typical 6:30 AM, 180 min, RPE 8

### NOT expected (and why):
- nutrition/lunch — time gate 1:30 PM not passed at 11 AM
- nutrition/dinner — time gate 8:00 PM not passed
- nutrition/pre_workout — DEPENDS: no training logged, but template exists. This is tricky — if the gap checker looks at unlogged training templates, it may or may not trigger pre-workout nutrition. **Possible** but not certain.
- nutrition/post_workout — no training event logged
- nutrition/snacks — too early (6 PM gate) and user is not "new"
- caffeine/afternoon — time gate 2 PM not passed
- supplements/post_workout — no training event logged
- supplements/evening — time gate 5 PM not passed
- training/saturday_pm — time gate 7 PM not passed (5 PM + 2h)
- alcohol — drinks_alcohol=False → hard skip

## Phase 1b — Pattern Tracking (LLM-dependent)

### Pattern 1: under_fueling_energy_crash (multi_day_sequence)
- Type: multi_day_sequence, 3 steps
- Both active pattern instances are in "monitoring" state with no trigger
- No nutrition events today to evaluate calorie levels
- **Expected: should_ask=false** — no trigger data to evaluate

### Pattern 2: hard_intervals_sleep_disruption (simple_direct)
- Type: simple_direct
- Trigger: cycling/running intervals at RPE ≥ 8
- No training events logged today (the cycling happened but isn't logged)
- **Expected: should_ask=false** — no trigger event exists in recent events

**Expected: 0 pattern intents**

*Note: The prompt improvement from the Arjun test should prevent the LLM from treating absent events as triggers.*

## Phase 2 — Situational Module Check (mixed code + LLM)

### Expected:

1. **recovery/recovery_checkin** — MEDIUM or HIGH
   - Trigger: "morning after training" — `days_since_training == 1` (yesterday had 2 sessions: swimming AM + strength PM)
   - Last training: yesterday PM strength (RPE 7)
   - RPE 7 < 8 → MEDIUM priority (if RPE were ≥ 8 → HIGH)
   - Additionally: yesterday AM was swimming (RPE 7) — double session day
   - LLM decides final question text

2. **hunger_satiety** — Possibly
   - Vikram has 3 hunger/satiety events total (Days 9, 10, 5)
   - 3 events ≥ 2 → past baseline phase
   - Last event was Day 5 (5 days ago) — under 7-day recheck threshold
   - Most recent was "normal appetite" (calm) — may stop asking after 2 consecutive calm
   - **Likely: SKIP** (not enough days for recheck, recent events are calm)

3. **body_composition** — SKIP
   - Last weigh-in: Day 5 (5 days ago)
   - Interval: 10 days → not yet due (need 10+ days since last)

4. **energy** — Possible (LLM-dependent)
   - No training events today → no post-training override
   - No energy events today → could ask
   - LLM may or may not trigger (no strong code-driven trigger)
   - **Likely: LLM decides, may ask as general check**

5. **mental_state** — Likely SKIP
   - Last mood: Day 7 "frustrated" (7 days ago) — this is in `_NEGATIVE_MOODS`
   - BUT: 7 days is quite old → LLM may consider it stale
   - If code check sees "frustrated" as last mood → triggers negative_followup
   - Wait — need to check: what are the mental state events? Day 10 (stressed, 10 days ago) and Day 7 (frustrated, 7 days ago)
   - Last mood = "frustrated" from 7 days ago → in `_NEGATIVE_MOODS` → triggers followup at HIGH
   - But: `days_since < 3` skip for positive moods only. For negative moods, it DOES trigger.
   - **Expected: HIGH** — negative mood followup for "frustrated" (7 days ago)
   - However: the code says `if last_mood_desc not in _NEGATIVE_MOODS and days_since < 3: return None` — this is the SKIP rule for recent POSITIVE moods. For negative moods, it always triggers.
   - Actually re-reading: the positive skip says if NOT negative AND < 3 days → skip. So for negative mood (frustrated), this skip doesn't apply. The code should flag it.
   - **Expected: mental_state at HIGH — negative mood followup**

6. **illness** — SKIP (no illness events, no active illness)

7. **injury** — SKIP (no injury events, no active injury)

8. **menstrual_cycle** — SKIP (male user, no memory)

### Expected situational intents:
- recovery/recovery_checkin — MEDIUM (morning after RPE 7 training)
- mental_state — HIGH (negative mood followup, "frustrated" 7 days ago) — **if code triggers it**
- Possibly energy — depends on LLM

## Phase 3 — Memory Follow-ups (LLM-dependent)

### Strong candidates:
1. **"I think I'm not eating enough..."** (under-fueling) — Day 9, count 2, active experiment
   - HIGH follow-up potential — has he maintained better eating since?
   - Related module: nutrition
   - **Strong candidate: LLM should flag this**

2. **"Thinking about getting a sports massage this week"** — Day 5, count 1
   - MEDIUM follow-up potential — did he get it?
   - Related module: recovery
   - Time-relevant: "this week" is now 5 days ago
   - **Strong candidate**

3. **"Race is 10 weeks out, need to start increasing run volume soon"** — Day 2, count 1
   - HIGH follow-up potential — time-sensitive, relevant to today's long ride day
   - Related module: training
   - **Strong candidate**

### Weaker candidate:
4. **"I think I need to adjust my training volume for next week"** — Day 7, count 1
   - LOW follow-up potential — already acted on it (shortened sessions Days 7-6)
   - LLM may skip as resolved

**Expected: 2-3 follow-up intents from mentions 1, 2, 3**

## Phase 4 — Priority Modifiers (deterministic)

### Rule 1 — Active Health:
- No active injury or illness → **no changes**

### Rule 2 — Post-Workout Nutrition:
- No recent workout (not logged) → **no changes**

### Rule 3 — Long Gap:
- Last conversation: yesterday PM (~18:25 IST, ~17h ago)
- `time_since_last.days` < 2 → **no changes**

### Rule 4 — 2nd Call Today:
- `call_sequence = 1` → **RULE DOES NOT APPLY**
- This is the key difference from Arjun's test: no demotion at all!

### Rule 5 — Dismissed Patterns:
- No dismissed patterns → **no changes**

### Rule 6 — Workout Mode:
- mode = "standard" → **no changes**

### No priority modifiers apply! All intents keep their original priorities.

## Final Expected Ranking (highest first)

| # | Intent | Priority | Source | Notes |
|---|--------|----------|--------|-------|
| 1 | sleep/last_night | CRITICAL | Module Gap | First call, sleep not logged |
| 2 | mental_state | HIGH | Situational | Negative mood followup (if triggered) |
| 3 | nutrition/breakfast | HIGH | Module Gap | Past 6:45 AM gate |
| 4 | training/saturday_am | HIGH | Module Gap | Past 8:30 AM gate |
| 5 | memory: under-fueling | HIGH | Memory Followup | Active experiment, nutrition |
| 6 | memory: race volume | HIGH | Memory Followup | Time-sensitive plan |
| 7 | recovery/checkin | MEDIUM | Situational | Morning after RPE 7 training |
| 8 | caffeine/morning | MEDIUM | Module Gap | Past 6:45 AM gate |
| 9 | supplements/morning | MEDIUM | Module Gap | Past 10 AM gate |
| 10 | memory: sports massage | MEDIUM | Memory Followup | If LLM flags it |
| 11 | memory: adjust volume | LOW | Memory Followup | If LLM flags (already resolved) |

**Total expected: 8-11 intents**

## What This Test Uniquely Covers (vs Arjun)

1. **First call of the day** — sleep is CRITICAL, no Rule 4 demotion
2. **Multiple training templates per day** — Saturday has 2 sessions
3. **Complex supplement stack** — 6 supplements across 3 timing groups
4. **drinks_alcohol=False** — alcohol module should be completely silent
5. **No injury/illness** — these situational modules should be completely silent
6. **Multi-day sequence pattern** — different from Arjun's simple_direct
7. **Active competition** — half-Ironman prep in competition memory
8. **More recent mentions** — 4 instead of 3, different categories
9. **Recovery-focused user** — sauna/cold plunge templates
10. **Negative mood from 7 days ago** — tests staleness handling for mental_state

## Known Issues to Watch
1. `data_history_depth: "new" (0 days)` — same bug as Arjun, should be ~14 days
2. Event times may show UTC not IST in shared context
3. Pre-workout nutrition may or may not trigger (depends on whether gap checker considers unlogged training templates)

---

## Actual Test Results (Run at 11:51 PM IST, Sunday 2026-03-08)

### Seed Data Fixes Required
1. **TrainingMemory**: `training_type` enum only allows `strength|cardio|sport_specific|mobility`. Fixed `swimming`→`sport_specific`, `cycling`/`running`→`cardio`.
2. **Pattern.related_patterns**: Expects `RelatedPattern` objects, not plain strings. Fixed to `{"pattern_id": "...", "relationship": "contributes_to"}`.

### Phase 1a Results (11 intents) — Mostly matches
- sleep/last_night → CRITICAL ✅
- nutrition/breakfast → HIGH ✅
- nutrition/lunch → HIGH (time gate passed at 11:51 PM, would FAIL at 11 AM)
- nutrition/dinner → HIGH (same)
- training/todays_workout × 2 → HIGH ✅ (both Saturday templates detected)
- caffeine/morning → MEDIUM ✅
- caffeine/afternoon → MEDIUM (would FAIL at 11 AM)
- supplements/morning → MEDIUM ✅
- supplements/evening → MEDIUM (would FAIL at 11 AM)
- competition/upcoming → MEDIUM (unexpected but reasonable — found "upcoming" in memory_notes)

### Phase 1b Results (1 intent) — Partial deviation
- CRITICAL nutrition/"today's calorie intake" from under_fueling pattern
- Expected 0 (no trigger), but LLM flagged proactive monitoring for multi_day_sequence
- This is arguably correct behavior: the pattern is about watching daily calorie intake

### Phase 2 Results (4 intents) — Matches with caveats
- recovery/checkin → MEDIUM ✅ (morning after RPE 7)
- recovery/action → LOW ✅
- hunger_satiety/baseline → LOW (says <2 events — events are outside 3-day window)
- body_composition/weight_check → LOW (says "no data" — event is outside 3-day window)
- mental_state → ABSENT (events outside 3-day recent_events window)
- **Design limitation**: `_fetch_recent_events` only gets 3 days of data, so modules with infrequent events (mental_state, body_composition, hunger_satiety) can't see their history

### Phase 3 Results (3 intents) — Good LLM judgment
- under-fueling followup → CRITICAL (LLM elevated from expected HIGH)
- sports massage → HIGH ✅
- race volume increase → HIGH ✅
- adjust volume → ABSENT ✅ (correctly skipped, already resolved)

### Phase 4 — No modifications applied ✅
- call_sequence = 1, no active injury/illness, standard mode

### Final List: 18 intents (after dedup removed 1)
CRITICAL (3): sleep, nutrition pattern, nutrition followup
HIGH (6): breakfast, lunch*, dinner*, training×1*, sports massage, race volume
MEDIUM (6): caffeine×2*, supplements×2*, competition, recovery checkin
LOW (3): hunger baseline, body comp, recovery action

*Would change if run at actual 11 AM IST
