# Home Screen — Complete UI & API Specification

> **What this file is:** The complete specification for the home screen — every widget, every data source, every query, and the exact API calls needed. The home screen is a composition of data from all modules. No unique computation happens here — it's all reads from existing collections.
>
> **Key principle:** The home screen answers one question: "What's my status right now?" Everything is about TODAY. No historical trends, no analytics, no coaching. Just current state at a glance.
>
> **Data loading strategy:** The frontend makes ~10-13 parallel API calls on app open. Each call is a small indexed read (<20ms). Total wall time ~50-80ms. Each response is cached and reused when the user taps into detail screens — no duplicate fetching.

---

## API Calls Required

The home screen requires these calls, all fired in parallel on app open:

```
 1. RecoveryAssessment (today)                         → recovery ring + readiness + warnings
 2. GET /v2/protein/progress                           → protein ring
 3. GET /v2/modules/sleep/events?date=today             → sleep card
 4. GET /v2/modules/energy/events?date=today            → energy level
 5. GET /v2/modules/mental_state/events?date=today      → stress level
 6. GET /v2/modules/training/events?date=today          → today's workout
 7. GET /v2/patterns/active                             → active pattern cards
 8. GET /v2/modules/nutrition/events?date=today          → meal count (also used by nutrition screen)
 9. GET /v2/modules/caffeine/events?date=today           → caffeine count
10. GET /v2/modules/alcohol/events?date=today            → alcohol count
11. GET /v2/modules/supplements/events?date=today        → supplements taken count
12. GET /v2/modules/supplements/memory                   → supplements planned count
13. GET /v2/modules/menstrual_cycle/memory               → cycle day + phase (only if tracking)
```

**Endpoint build status:**

| # | Endpoint | Built? | Notes |
|---|---|---|---|
| 1 | Recovery assessment query | **No** — spec'd in RECOVERY_UI.md, needs `GET /v2/recovery` route | Direct DB read on `RecoveryAssessment` collection works as fallback |
| 2 | Protein progress | **Yes** | |
| 3 | Sleep events | **Yes** (CRUD) | |
| 4 | Energy events | **Yes** (CRUD) | |
| 5 | Mental state events | **Yes** (CRUD) | |
| 6 | Training events | **Yes** (CRUD) | |
| 7 | Active patterns | **No** — spec'd in PATTERNS_UI.md, needs `GET /v2/patterns/active` route | |
| 8 | Nutrition events | **Yes** (CRUD) | |
| 9 | Caffeine events | **Yes** (CRUD) | |
| 10 | Alcohol events | **Yes** (CRUD) | |
| 11 | Supplement events | **Yes** (CRUD) | |
| 12 | Supplement memory | **Yes** (generic memory route) | |
| 13 | Menstrual cycle memory | **Yes** (generic memory route) | |

**Two endpoints need to be built:** Recovery detail route and Active patterns route. Everything else is ready.

---

## Widget Specifications

### Widget 1: Recovery Ring

**Purpose:** "How recovered am I? Should I train hard today?"

**Data source:** `RecoveryAssessment` — today's assessment document.

**Query:**

```python
assessment = db["RecoveryAssessment"].find_one(
    {
        "user_id": user_id,
        "assessment_date": {"$gte": today_start, "$lte": today_end},
    },
    sort=[("assessment_date", -1)],
)
```

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Bank score | `bank.balance` | 0-100 integer. Ring fill percentage |
| Bank state | `bank.state` | "full" / "moderate" / "low" / "depleted" — text label |
| Readiness sentence | `readiness.recommendation` | One-liner: "Upper body fresh — good day for pressing" |
| Ring color | Derived from score | Green: 70+. Yellow: 40-69. Red: <40 |

**If no assessment today:**
```json
{
    "available": false,
    "reason": "Log your sleep to see today's recovery"
}
```
Show a prompt card: "Log your sleep to unlock recovery" with tap → sleep logging form.

**Tap action:** Navigate to Recovery Detail Screen (RECOVERY_UI.md).

**Computation:** None. Direct read.

---

### Widget 2: Protein Ring

**Purpose:** "How's my protein intake tracking today?"

**Data source:** `GET /v2/protein/progress`

**Response:**

```json
{
    "date": "2026-03-27",
    "consumed_g": 85.2,
    "target_g": 120.0,
    "target_met": false,
    "progress_percentage": 71.0,
    "meal_count": 3
}
```

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Consumed grams | `consumed_g` | "85g" — inside or below the ring |
| Target grams | `target_g` | "/ 120g" — subtle label |
| Ring fill | `progress_percentage` | 0-100, capped |
| Ring color | Derived | Green: target_met. Yellow: >50%. Red: <50% |

**If `target_g` is null:** Show "Set protein goal" prompt instead of a ring. Tap → target setting.

**Tap action:** Navigate to Nutrition Detail Screen (NUTRITION_UI.md).

**Computation:** None. Direct read from protein progress endpoint.

---

### Widget 3: Sleep Card

**Purpose:** "How did I sleep last night?"

**Data source:** `GET /v2/modules/sleep/events?start_date={today_start}&end_date={today_end}`

**Client-side filtering:** Find the main sleep event (where `nap != true`). Use the latest one if multiple exist.

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Duration | `duration_hours` | "7.5h" |
| Quality | `sleep_quality` | "7/10" |
| Restfulness | `restfulness` | "Rested" — word label |
| Color | Derived from quality | Green: 7+. Yellow: 5-6. Red: <5 |

**If no sleep logged today:**

Show a prompt card: "How did you sleep?" with tap → opens `POST /v2/sleep/log` form.

This is the **most important prompt** on the home screen — sleep gates the recovery assessment. Without sleep, there's no recovery score, no readiness recommendation, no warnings. The prompt should be visually prominent.

**Tap action:** Navigate to Sleep Detail Screen (SLEEP_UI.md).

**Computation:** None. Direct read, client picks the non-nap event.

---

### Widget 4: Energy Level

**Purpose:** "How am I feeling right now?"

**Data source:** `GET /v2/modules/energy/events?start_date={today_start}&end_date={today_end}`

**Client-side:** Use the latest energy event today. If multiple exist (morning check-in + afternoon check-in), show the most recent.

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Energy level | `energy_level` | "6/10" |
| Trend | `trend` | "Stable" / "Rising" / "Declining" / "Crashed" — optional, show if set |
| Color | Derived from level | Green: 7+. Yellow: 4-6. Red: 1-3 |

**If no energy event today:** Don't show this widget at all. No prompt — energy is captured conversationally, not manually logged.

**Tap action:** None (no dedicated energy screen). Could optionally expand to show contributing factors if set.

**Computation:** None. Direct read.

---

### Widget 5: Stress Level

**Purpose:** "Am I stressed today?"

**Data source:** `GET /v2/modules/mental_state/events?start_date={today_start}&end_date={today_end}`

**Client-side:** Use the latest MentalStateEvent today. Only display if `stress_level` is set.

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Stress level | `stress_level` | "7/10" |
| Mood word | `mood_description` | "Stressed" / "Anxious" / "Calm" — optional |
| Color | Derived from level | Green: 1-3. Yellow: 4-6. Red: 7+ |

**If no mental state event today or stress_level is null:** Don't show this widget. Same as energy — conversationally captured.

**Tap action:** None (no dedicated mental state screen).

**Computation:** None. Direct read.

**Display note:** Energy and stress can be shown as a compact pair:

```
⚡ Energy: 6/10     🧠 Stress: 4/10
```

---

### Widget 6: Active Patterns

**Purpose:** "What patterns has the system noticed about me?"

**Data source:** `GET /v2/patterns/active` (spec'd in PATTERNS_UI.md)

**Query (from PATTERNS_UI.md):**

```python
active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})

active_cards = []
if active_doc:
    for inst in active_doc.get("active_patterns", []):
        if inst["status"] == "tracking":
            pattern = db["Pattern"].find_one(
                {"pattern_id": inst["pattern_id"]},
                {"pattern_name": 1, "pattern_description": 1, "confidence": 1, "suggestion_text": 1},
            )
            if pattern:
                active_cards.append({
                    "instance_id": inst["instance_id"],
                    "pattern_name": pattern["pattern_name"],
                    "confidence": pattern["confidence"],
                    "suggestion": pattern.get("suggestion_text"),
                    "started_tracking": inst["started_tracking"],
                })
```

**Fields displayed per pattern card:**

| Element | Source Field | Notes |
|---|---|---|
| Pattern name | `pattern_name` | "Late Caffeine → Poor Sleep" |
| Confidence | `confidence` | "Confirmed" / "Emerging" / "Suspected" — badge |
| Suggestion | `suggestion_text` | "Try keeping caffeine before 2 PM" — one-liner |

**If no active patterns:** Don't show this section at all.

**Maximum cards on home screen:** 3. If more exist, show "View all patterns" link.

**Tap action:** Navigate to Pattern Detail (PATTERNS_UI.md Section 2).

**Computation:** 1-2 queries (active doc + pattern details). Already spec'd in PATTERNS_UI.md.

---

### Widget 7: Today's Workout

**Purpose:** "What did I train today?"

**Data source:** `GET /v2/modules/training/events?start_date={today_start}&end_date={today_end}&limit=1`

**Client-side:** Use the most recent training event today. If none, don't show this widget.

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Session name | `training_name` | "Push Day A" or "Upper Body" |
| Training type | `training_type` | "Strength" / "Cardio" / "HIIT" — badge |
| Time | `event_date` | "2:30 PM" — when the session was logged |
| Session quality | `performance_summary.session_quality` | "Strong" / "Normal" / "Below normal" — if available (from Conversation.performance_summary) |
| Brief stat | Derived | Exercise count or duration: "6 exercises" or "45 min" |

**If no training today:** Don't show this widget. No "plan your workout" prompt — we're trackers, not coaches.

**Tap action:** Navigate to Workout Detail Screen (WORKOUT_VIEW_UI.md).

**Computation:** None. Direct read. Session quality comes from the linked Conversation document's `performance_summary` field (if the workout was logged via voice/workout mode).

---

### Widget 8: Meals Logged

**Purpose:** "What have I eaten today?"

**Data source:** `GET /v2/modules/nutrition/events?start_date={today_start}&end_date={today_end}`

This call is already made for the protein ring calculation (client sums protein_g across events). No additional call needed.

**Fields displayed:**

| Element | Source | Notes |
|---|---|---|
| Meal count | Count of events | "3 meals logged" |
| Total calories | `sum(event.total_calories)` | "1,840 cal" |
| Processing indicator | Any event with `processing_status == "processing"` | Show spinner if a meal is still being analyzed |

**If no meals today:** Show "0 meals logged" — not a prompt. The FAB handles logging.

**Tap action:** Navigate to Nutrition Detail Screen (NUTRITION_UI.md).

**Computation:** Client counts events and sums calories. Trivial.

---

### Widget 9: Supplements Status

**Purpose:** "Did I take my supplements?"

**Data sources:**
- `GET /v2/modules/supplements/events?start_date={today_start}&end_date={today_end}` — what was taken
- `GET /v2/modules/supplements/memory` — what's planned (baseline)

**Client-side computation:**

```python
# Count active planned supplements
planned = [s for s in memory["templates"]["usual_supplements"] if s["status"] == "active"]
planned_count = len(planned)

# Count taken today (unique supplement names across all events)
taken_names = set()
for event in today_events:
    for supp in event["supplements_taken"]:
        if supp["taken"]:
            taken_names.add(supp["supplement_name"].lower())
taken_count = len(taken_names)
```

**Fields displayed:**

| Element | Source | Notes |
|---|---|---|
| Adherence text | Client computed | "3/5 taken" |
| Color | Derived | Green: all taken. Yellow: some. Grey: none |

**If no supplement plan exists (new user):** Don't show this widget. It appears after the nightly job builds the plan from logged events.

**Tap action:** Navigate to Supplements Detail Screen (SUPPLEMENTS_UI.md).

---

### Widget 10: Caffeine Count

**Purpose:** "How much caffeine today?"

**Data source:** `GET /v2/modules/caffeine/events?start_date={today_start}&end_date={today_end}`

**Fields displayed:**

| Element | Source | Notes |
|---|---|---|
| Count | Event count | "2 coffees" or "No caffeine" |
| Icon | Derived from latest `source` | Coffee cup / tea cup / energy drink can |

**If no caffeine events:** Show "No caffeine ✅" — positive reinforcement for those trying to cut down, neutral for others.

**Tap action:** Navigate to Caffeine Detail Screen (CAFFEINE_UI.md).

**Computation:** Client counts events.

---

### Widget 11: Alcohol Count

**Purpose:** "Any drinks today?"

**Data source:** `GET /v2/modules/alcohol/events?start_date={today_start}&end_date={today_end}`

**Fields displayed:**

| Element | Source | Notes |
|---|---|---|
| Standard drinks | `sum(event.total_standard_drinks)` | "2 drinks" or "No drinks" |
| Color | Derived | Green: 0. Yellow: 1-2. Red: 3+ |

**If no alcohol events:** Show "No drinks ✅"

**Tap action:** Navigate to Alcohol Detail Screen (ALCOHOL_UI.md).

**Computation:** Client sums standard drinks.

---

### Widget 12: Cycle Status

**Purpose:** "Where am I in my cycle?"

**Data source:** `GET /v2/modules/menstrual_cycle/memory`

**Visibility rule:** This widget is **completely invisible** unless:
- `memory.available == true` AND
- `memory.memory.current_cycle` is not null AND
- `memory.memory.current_cycle.current_day` is not null

**Fields displayed:**

| Element | Source Field | Notes |
|---|---|---|
| Cycle day | `current_cycle.current_day` | "Day 14" |
| Phase | `current_cycle.current_phase` | "Follicular" — with phase color |
| Period prediction | `current_cycle.next_period_predicted` | "Period in 5 days" — only if within 7 days |
| Phase color | Derived | Red: menstrual. Pink: follicular. Purple: ovulation. Blue: luteal |

**Tap action:** Navigate to Menstrual Cycle Detail Screen (MENSTRUAL_CYCLE_UI.md).

**Computation:** Client calculates days until next period from `next_period_predicted`.

---

### Widget 13: Warnings & Alerts

**Purpose:** "Is there anything I should be aware of?"

**Data sources:**
- `RecoveryAssessment.warnings` — from the recovery query (Widget 1)
- `MenstrualCycleMemory.current_cycle.next_period_predicted` — from the cycle query (Widget 12)

**Only displayed if warnings exist.** No placeholder, no empty state.

**Fields displayed:**

| Element | Source | Notes |
|---|---|---|
| Recovery warnings | `RecoveryAssessment.warnings` | List of strings: "Active shoulder pain — avoid overhead", "5 consecutive hard days" |
| Period approaching | Client computed | "Period expected in 2 days" — only if within 3 days |

**Display:** Compact alert cards with warning icon. Color: yellow for awareness, red for urgent (injury, depleted bank).

**Tap action:** Recovery warnings → Recovery Detail Screen. Period alert → Menstrual Cycle Screen.

**Computation:** None for warnings (direct read). Client computes days-until-period.

---

### Floating Action Button (FAB)

**Purpose:** Quick logging from the home screen.

**Position:** Bottom-right, persistent.

**Tap opens a bottom sheet:**

| Option | Icon | Action |
|---|---|---|
| Log Meal (Photo) | Camera | Open camera → `POST /v2/nutrition/analyze` with image |
| Log Meal (Text) | Keyboard | Text input → `POST /v2/nutrition/analyze` with description |
| Log Sleep | Moon | Open sleep form → `POST /v2/sleep/log` |
| Voice Conversation | Mic | Start voice conversation (standard mode) |

**The FAB primarily serves nutrition logging** (most frequent action) but also provides quick access to sleep logging and voice conversations.

---

## Visibility Rules Summary

Not all widgets appear for all users. The home screen adapts based on available data:

| Widget | When it appears | When it's hidden |
|---|---|---|
| Recovery ring | RecoveryAssessment exists for today | No assessment (show "Log sleep" prompt instead) |
| Protein ring | Always (shows 0/target or "Set goal" prompt) | Never hidden |
| Sleep card | Always (shows data or "Log sleep" prompt) | Never hidden |
| Energy | EnergyEvent exists today | No energy event today |
| Stress | MentalStateEvent with stress_level exists today | No mental state event or stress_level is null |
| Active patterns | At least 1 active pattern with status=tracking | No active patterns |
| Today's workout | TrainingEvent exists today | No training today |
| Meals logged | Always (shows count or "0 meals") | Never hidden |
| Supplements | SupplementsMemory has active usual_supplements | No supplement plan built yet |
| Caffeine | Always ("2 coffees" or "No caffeine") | Never hidden |
| Alcohol | Always ("1 drink" or "No drinks") | Never hidden |
| Cycle status | MenstrualCycleMemory.current_cycle exists | User doesn't track cycle |
| Warnings | RecoveryAssessment.warnings is non-empty or period within 3 days | No warnings and period not imminent |
| FAB | Always | Never hidden |

**Minimum home screen (brand new user, nothing logged):**
- Protein ring: "Set your protein goal"
- Sleep card: "How did you sleep?"
- Meals: "0 meals logged"
- Caffeine: "No caffeine"
- Alcohol: "No drinks"
- FAB

**Maximum home screen (power user, everything logged):**
All 13 widgets + warnings + FAB.

---

## Refresh Behavior

**On app open:** All 13 calls fired in parallel.

**Pull-to-refresh:** Re-fires all calls.

**After logging an action (meal, sleep, etc.):** Refresh only the affected widget:
- After meal logged → refresh nutrition events + protein progress
- After sleep logged → refresh sleep events + recovery assessment
- After voice conversation → refresh all (conversation can affect any module)

**Background refresh:** When app returns from background, re-fire all calls if >5 minutes have passed.

---

## Complete Query Map

For implementation reference — exactly what to query and what to extract:

### Query 1: Recovery Assessment

```python
# Collection: RecoveryAssessment
# Endpoint: GET /v2/recovery?date=today (NOT YET BUILT — needs route)
# Fallback: direct DB read

assessment = db["RecoveryAssessment"].find_one(
    {"user_id": user_id, "assessment_date": {"$gte": today_start, "$lte": today_end}},
    sort=[("assessment_date", -1)],
)

# Extract for home screen:
home_recovery = None
if assessment:
    home_recovery = {
        "score": assessment["bank"]["balance"],
        "state": assessment["bank"]["state"],
        "readiness": assessment["readiness"]["recommendation"],
        "warnings": assessment.get("warnings", []),
    }
```

### Query 2: Protein Progress

```python
# Endpoint: GET /v2/protein/progress (BUILT)
# Returns: consumed_g, target_g, target_met, progress_percentage, meal_count
```

### Query 3: Sleep Events

```python
# Endpoint: GET /v2/modules/sleep/events?start_date=today (BUILT - CRUD)
# Client filters: nap != true, takes latest

sleep_events = response["events"]
main_sleep = next((e for e in sleep_events if not e.get("nap")), None)

if main_sleep:
    home_sleep = {
        "duration": main_sleep["duration_hours"],
        "quality": main_sleep["sleep_quality"],
        "restfulness": main_sleep.get("restfulness"),
    }
```

### Query 4: Energy Events

```python
# Endpoint: GET /v2/modules/energy/events?start_date=today (BUILT - CRUD)
# Client takes latest event

energy_events = response["events"]
if energy_events:
    latest = energy_events[0]  # sorted by event_date desc
    home_energy = {
        "level": latest.get("energy_level"),
        "trend": latest.get("trend"),
    }
```

### Query 5: Mental State Events

```python
# Endpoint: GET /v2/modules/mental_state/events?start_date=today (BUILT - CRUD)

mental_events = response["events"]
if mental_events:
    latest = mental_events[0]
    if latest.get("stress_level"):
        home_stress = {
            "level": latest["stress_level"],
            "mood": latest.get("mood_description"),
        }
```

### Query 6: Training Events

```python
# Endpoint: GET /v2/modules/training/events?start_date=today&limit=1 (BUILT - CRUD)

training_events = response["events"]
if training_events:
    latest = training_events[0]
    home_training = {
        "name": latest.get("training_name"),
        "type": latest.get("training_type"),
        "time": latest.get("event_date"),
    }
```

### Query 7: Active Patterns

```python
# Endpoint: GET /v2/patterns/active (NOT YET BUILT — needs route)
# Spec'd in PATTERNS_UI.md

# Returns list of active pattern cards with name, confidence, suggestion
# Home screen shows max 3
```

### Query 8: Nutrition Events

```python
# Endpoint: GET /v2/modules/nutrition/events?start_date=today (BUILT - CRUD)

nutrition_events = response["events"]
home_nutrition = {
    "meal_count": len(nutrition_events),
    "total_calories": sum(e.get("total_calories", 0) or 0 for e in nutrition_events),
    "has_processing": any(e.get("processing_status") == "processing" for e in nutrition_events),
}
```

### Query 9: Caffeine Events

```python
# Endpoint: GET /v2/modules/caffeine/events?start_date=today (BUILT - CRUD)

caffeine_events = response["events"]
home_caffeine = {
    "count": len(caffeine_events),
    "latest_source": caffeine_events[0].get("source") if caffeine_events else None,
}
```

### Query 10: Alcohol Events

```python
# Endpoint: GET /v2/modules/alcohol/events?start_date=today (BUILT - CRUD)

alcohol_events = response["events"]
home_alcohol = {
    "standard_drinks": sum(e.get("total_standard_drinks", 0) or 0 for e in alcohol_events),
}
```

### Query 11+12: Supplements Events + Memory

```python
# Endpoint: GET /v2/modules/supplements/events?start_date=today (BUILT - CRUD)
# Endpoint: GET /v2/modules/supplements/memory (BUILT - memory route)

supp_events = response_events["events"]
supp_memory = response_memory.get("memory", {})

# Count taken
taken_names = set()
for event in supp_events:
    for supp in event.get("supplements_taken", []):
        if supp.get("taken"):
            taken_names.add(supp["supplement_name"].lower())

# Count planned
usual = supp_memory.get("templates", {}).get("usual_supplements", [])
planned = [s for s in usual if s.get("status") == "active"]

home_supplements = {
    "taken": len(taken_names),
    "planned": len(planned),
}
```

### Query 13: Menstrual Cycle Memory

```python
# Endpoint: GET /v2/modules/menstrual_cycle/memory (BUILT - memory route)

cycle_memory = response.get("memory", {})
current_cycle = cycle_memory.get("current_cycle")

if current_cycle and current_cycle.get("current_day"):
    home_cycle = {
        "day": current_cycle["current_day"],
        "phase": current_cycle["current_phase"],
        "next_period": current_cycle["next_period_predicted"],
    }
```

---

## Endpoints That Need to Be Built

| Endpoint | Purpose | Spec'd in |
|---|---|---|
| `GET /v2/recovery?date={date}` | Fetch RecoveryAssessment for a date | RECOVERY_UI.md |
| `GET /v2/patterns/active` | Fetch active pattern instances with pattern details | PATTERNS_UI.md |

Both are already fully specified with exact queries and response structures in their respective UI docs. They just need to be coded as FastAPI routes.

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Data loading | 10-13 parallel API calls, cached for detail screen reuse |
| No combined endpoint | Individual calls are small, parallel, and independently cacheable |
| Always visible | Protein ring, sleep card, meals count, caffeine, alcohol, FAB |
| Conditionally visible | Recovery (needs sleep), energy (needs event), stress (needs event), patterns (needs active), workout (needs training), supplements (needs plan), cycle (needs tracking), warnings (needs data) |
| No scheduling/prediction | "Today's training" shows what was logged, not what's planned |
| Sleep prompt | Most important prompt — gates recovery. Visually prominent when no sleep logged |
| Protein prompt | "Set your protein goal" if no target set |
| Energy + stress | Compact pair, only if conversationally captured today |
| Patterns | Cards on home screen, max 3 |
| Warnings | From recovery assessment + period prediction. Only if non-empty |
| FAB options | Meal photo, meal text, sleep log, voice conversation |
| Refresh | All calls on open + pull-to-refresh + targeted refresh after actions |
| Endpoints to build | 2 — recovery detail route + active patterns route |
