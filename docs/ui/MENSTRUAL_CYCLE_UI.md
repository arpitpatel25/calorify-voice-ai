# Menstrual Cycle — Complete UI & API Specification

> **What this file is:** The complete specification for the menstrual cycle view — home screen widget, detail screen, phase timeline, symptom tracking, predictions, and cross-module correlations. Every data field, query, and section specified for direct frontend implementation.
>
> **Philosophy reference:** See `docs/MENSTRUAL_CYCLE_DESIGN.md` for the full feature design, integration points, and privacy considerations.
>
> **Key concept:** The cycle is an INPUT to other systems (recovery, patterns, sleep). The standalone screen shows cycle-specific data + how the cycle affects training, recovery, and sleep.
>
> **Visibility rule:** This entire module — home widget, nav item, everything — is INVISIBLE unless the user has menstrual cycle events in their history or has explicitly enabled tracking.

---

## Home Screen Cycle Widget

### What to display:

| Element | Source | How |
|---|---|---|
| Current cycle day | `MenstrualCycleMemory.current_cycle` | `current_day` — "Day 14" |
| Current phase | `MenstrualCycleMemory.current_cycle` | `current_phase` — "Follicular" |
| Phase color | Derived | Red: menstrual. Pink: follicular. Purple: ovulation. Blue: luteal |
| Period prediction | `MenstrualCycleMemory.current_cycle` | `next_period_predicted` — "Period in 5 days" or "Period expected today" |

### Query for the widget:

```python
# ONE query — cycle memory has everything
memory = GET /v2/modules/menstrual_cycle/memory

if not memory["available"]:
    # Don't show widget at all
    return None

cycle = memory["memory"]["current_cycle"]

if cycle is None or cycle.get("current_day") is None:
    # Cycle tracking enabled but no period logged yet
    return {"prompt": "Log your period to start tracking"}

widget = {
    "day": cycle["current_day"],
    "phase": cycle["current_phase"],
    "next_period": cycle["next_period_predicted"],
    "days_until_period": (next_period_date - today).days,
}
```

**If no cycle data:** Don't show the widget. Completely invisible.

**If tracking enabled but no period logged:** Show a prompt card: "Log your period to start cycle tracking."

**Total queries: 1.**

### Widget interaction:

Tap → navigates to the full Cycle Detail Screen.

---

## Full Cycle Detail Screen

### Data sources:

```
1. GET /v2/modules/menstrual_cycle/memory         → current cycle state + baselines
2. GET /v2/modules/menstrual_cycle/events?start_date=<today>  → today's symptoms
3. GET /v2/modules/menstrual_cycle/events?start_date=<90d_ago>&end_date=<today>  → cycle history
```

Plus cross-module queries for correlation section:
```
4. RecoveryAssessment (today's) — recovery score in current phase
5. TrainingEvent (this cycle) — training during this cycle
6. SleepEvent (last 7d) — sleep quality in current phase
```

---

## Detail Screen Sections — Field Mapping

### Section 1: Cycle Status (Hero)

The main view — where the user is in their cycle right now.

| Element | Source | Notes |
|---|---|---|
| Current day | `current_cycle.current_day` | "Day 14" — large number |
| Current phase | `current_cycle.current_phase` | "Follicular" — with phase color |
| Cycle started | `current_cycle.started` | "Started Mar 14" |
| Next period | `current_cycle.next_period_predicted` | "Expected Apr 11" or "In 5 days" |
| Cycle length (average) | `baselines.average_cycle_length` | "Your typical cycle: 28 days" |
| Period duration (average) | `baselines.average_period_duration` | "Period usually lasts 5 days" |
| Cycle regularity | `baselines.cycle_regularity` | "Regular" / "Somewhat regular" / "Irregular" |

**Visual:** Circular phase diagram showing the 4 phases as colored arcs, with a marker on the current day. Or a horizontal timeline:

```
[■■■■■|░░░░░░░░|●●●|▓▓▓▓▓▓▓▓▓▓▓▓]
 Men.  Follicular Ovu    Luteal
       ↑ You are here (Day 14)
```

**Phase descriptions (on tap/info):**

| Phase | What it means for training |
|---|---|
| **Menstrual** (Days 1-5) | Period. Energy often low. Some athletes feel strong, others need lighter loads. Listen to your body. |
| **Follicular** (Days 6-13) | Rising estrogen. Typically your BEST phase for strength, power, and PRs. Push hard here. |
| **Ovulation** (~Days 14-16) | Peak estrogen. High energy but slightly increased injury risk (ligament laxity). Good for performance, warm up well. |
| **Luteal** (Days 17-28) | Progesterone rises. Energy typically dips. Higher perceived effort. Endurance may decrease. Normal to feel heavier/slower. |

**Computation:** None. Direct read from memory.

---

### Section 2: Today's Symptoms

Symptoms logged today via voice or manual entry.

**Query:**

```python
today_events = GET /v2/modules/menstrual_cycle/events?start_date={today}&end_date={today}
```

**Per-symptom display:**

| Element | Source Field | Notes |
|---|---|---|
| Symptom name | `symptoms[].symptom` | "Cramps", "Fatigue", etc. |
| Severity | `symptoms[].severity` | 1-10 scale, bar or dot indicator |
| Severity color | Derived | Green 1-3, Yellow 4-6, Red 7-10 |

**Additional fields from today's event:**

| Element | Source Field | Notes |
|---|---|---|
| Flow intensity | `flow_intensity` | "Heavy" — only during menstrual phase |
| Energy level | `energy_level` | "Energy: 4/10" |
| Mood | `mood` | Free text |
| Training impact | `training_impact` | "Reduced intensity" / "Skipped" / etc. |
| Notes | `notes` | Free text |

**If no symptoms logged today:** "How are you feeling today? Log symptoms via voice or tap to add."

**Typical vs actual (if baselines exist):**

Show a comparison when the user has enough history:

```
Cramps today: 7/10
Your typical for Day 2: 5/10  ← from baselines.typical_symptoms_by_phase["menstrual"]
```

This helps users notice when symptoms are worse or better than their normal.

**Computation:** Client-side comparison of today's severity vs `baselines.typical_symptoms_by_phase[current_phase]`.

---

### Section 3: Phase Impact on Training & Recovery

Cross-reference cycle phase with recovery and training data. Pure data display — not coaching.

#### 3a: Recovery Score

**Query:**

```python
assessment = db["RecoveryAssessment"].find_one({
    "user_id": user_id,
    "assessment_date": {"$gte": today_start, "$lte": today_end},
})
```

| Element | Source | Notes |
|---|---|---|
| Today's recovery score | `RecoveryAssessment.bank.balance` | "Recovery: 52" |
| Bank state | `RecoveryAssessment.bank.state` | "Low" |
| Phase note | Client composed | "You're in your luteal phase — recovery scores are typically lower" |

**If no recovery assessment:** "Log your sleep to see today's recovery."

#### 3b: Training This Cycle

**Query:**

```python
cycle_training = list(db["TrainingEvent"].find({
    "user_id": user_id,
    "event_date": {"$gte": cycle_start, "$lte": today},
    "deleted": {"$ne": True},
}))
```

| Element | Computation | Notes |
|---|---|---|
| Sessions this cycle | Count of events | "6 sessions so far this cycle" |
| Sessions by phase | Group by phase (using day → phase mapping) | "Follicular: 3, Luteal: 2, Menstrual: 1" |

#### 3c: Sleep Quality (Last 7 Days)

**Query:**

```python
recent_sleep = list(db["SleepEvent"].find({
    "user_id": user_id,
    "event_date": {"$gte": seven_days_ago, "$lte": today},
    "nap": {"$ne": True},
    "deleted": {"$ne": True},
}))
```

| Element | Computation | Notes |
|---|---|---|
| Avg sleep quality | Average of `sleep_quality` across events | "Sleep quality: 6.2/10 this week" |
| Avg duration | Average of `duration_hours` | "Avg: 6.8h" |

**Display:** One line showing sleep trend in the context of the current phase.

---

### Section 4: Cycle History

Past cycles displayed as a timeline or calendar.

**Query:**

```python
# All period_start events (to reconstruct cycles)
period_starts = list(db["MenstrualCycleEvent"].find({
    "user_id": user_id,
    "event_type": "period_start",
    "deleted": {"$ne": True},
}, sort=[("event_date", -1)], limit=12))

# All events in last 90 days (for symptom patterns)
all_events = GET /v2/modules/menstrual_cycle/events?start_date={90d_ago}&end_date={today}
```

**Per-cycle display:**

| Element | Computation | Notes |
|---|---|---|
| Cycle start date | `period_start.event_date` | "Mar 14" |
| Cycle length | Next period_start - this period_start | "28 days" |
| Period duration | period_end - period_start (or count of menstrual-phase days) | "5 days" |
| Symptoms logged | Count of symptom events in this cycle | "12 symptom logs" |

**Visual:** Timeline showing cycles as colored bars:

```
Cycle 6: Mar 14 — Apr 10 (28 days)
  [■■■■■|░░░░░░░░|●●●|▓▓▓▓▓▓▓▓▓▓▓▓]

Cycle 5: Feb 14 — Mar 13 (28 days)
  [■■■■■|░░░░░░░░|●●●|▓▓▓▓▓▓▓▓▓▓▓▓]

Cycle 4: Jan 18 — Feb 13 (27 days)
  [■■■■|░░░░░░░░|●●●|▓▓▓▓▓▓▓▓▓▓▓▓]
```

---

### Section 5: Symptom Trends

How symptoms change across the cycle and over time.

**Data source:** `baselines.typical_symptoms_by_phase` from memory + recent events.

**Display:** Heatmap or chart showing common symptoms by phase:

```
              Menstrual  Follicular  Ovulation  Luteal
Cramps          ████       ░           ░         ██
Fatigue         ███        ░           ░         ████
Bloating        ██         ░           ░         ███
Mood swings     ██         ░           ░         ████
Back pain       ███        ░           ░         █
Insomnia        █          ░           ░         ██
```

Each cell intensity based on `avg_severity` from `typical_symptoms_by_phase`.

**If not enough data:** "Log symptoms for 2-3 cycles to see your patterns."

**Computation:** Direct read from baselines. No query-time computation.

---

### Section 6: Prediction & Planning

Forward-looking view of upcoming cycle events.

| Element | Source | Computation |
|---|---|---|
| Next period date | `current_cycle.next_period_predicted` | Direct read |
| Days until period | Client | `next_period_predicted - today` |
| Predicted phase next week | Client | `current_day + 7 → phase_from_day()` |
| Confidence | `baselines.cycle_regularity` | "Regular" = high confidence, "Irregular" = show range |

**Display:**

```
Next period: Apr 11 (in 5 days)
Confidence: High (your cycles are regular)

Next 7 days:
  Today (Day 23): Luteal
  Apr 7-10: Luteal
  Apr 11: Period expected
```

**For irregular cycles:**

```
Next period: Around Apr 8-14
Confidence: Low (your cycles vary between 26-33 days)
```

The range is computed from `min(cycle_lengths)` to `max(cycle_lengths)` from history.

---

## Period Logging

### From the cycle screen:

**"Log Period" button** — prominent when not in menstrual phase.

**Logging form fields:**

| Field | Input Type | Required | API Field |
|---|---|---|---|
| Event type | Auto-set or selector | Yes | `event_type` (period_start / period_end) |
| Flow intensity | 4-option selector | Recommended | `flow_intensity` |
| Date | Date picker (defaults to today) | Yes | `event_date` |
| Symptoms | Multi-select with severity sliders | Optional | `symptoms` |
| Energy | Slider 1-10 | Optional | `energy_level` |
| Training impact | 4-option selector | Optional | `training_impact` |
| Notes | Text field | Optional | `notes` |

### API call:

Currently via CRUD route:

```
POST /v2/modules/menstrual_cycle/events
Content-Type: application/json

{
    "event_data": {
        "event_type": "period_start",
        "flow_intensity": "heavy",
        "symptoms": [
            {"symptom": "cramps", "severity": 7},
            {"symptom": "fatigue", "severity": 5}
        ],
        "energy_level": 4,
        "training_impact": "reduced_intensity",
        "notes": "Bad cramps, took ibuprofen"
    },
    "source": "manual"
}
```

**After logging period_start:** The post-conversation worker's menstrual cycle hook fires (if via voice) or a direct call to `on_period_start()` would be needed for manual logging. **Note:** Manual period_start logging does NOT currently trigger the instant cycle state update — this hook only exists in the post-conversation pipeline. A dedicated `POST /v2/menstrual-cycle/log` endpoint (like sleep has) would solve this.

---

## Complete API Response Structures

### Memory Response:

```
GET /v2/modules/menstrual_cycle/memory

{
    "available": true,
    "memory": {
        "user_id": "user_123",
        "module": "menstrual_cycle",
        "baselines": {
            "average_cycle_length": 28,
            "average_period_duration": 5,
            "cycle_regularity": "regular",
            "typical_symptoms_by_phase": {
                "menstrual": [
                    {"symptom": "cramps", "avg_severity": 5.5, "occurrence_rate": 0.9},
                    {"symptom": "fatigue", "avg_severity": 4.2, "occurrence_rate": 0.7},
                    {"symptom": "back_pain", "avg_severity": 3.8, "occurrence_rate": 0.6}
                ],
                "luteal": [
                    {"symptom": "bloating", "avg_severity": 4.0, "occurrence_rate": 0.8},
                    {"symptom": "mood_swings", "avg_severity": 3.5, "occurrence_rate": 0.65},
                    {"symptom": "cravings", "avg_severity": 5.0, "occurrence_rate": 0.7}
                ],
                "follicular": [],
                "ovulation": []
            },
            "typical_energy_by_phase": {
                "menstrual": 4.5,
                "follicular": 7.2,
                "ovulation": 7.8,
                "luteal": 5.1
            },
            "typical_training_impact_by_phase": {
                "menstrual": "reduced_intensity",
                "follicular": "no_impact",
                "ovulation": "no_impact",
                "luteal": "reduced_intensity"
            }
        },
        "current_cycle": {
            "cycle_number": 6,
            "started": "2026-03-14T00:00:00Z",
            "estimated_end": "2026-04-11T00:00:00Z",
            "current_phase": "luteal",
            "current_day": 14,
            "next_period_predicted": "2026-04-11T00:00:00Z"
        }
    }
}
```

### Event Response:

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "menstrual_cycle",
    "event_date": "2026-03-27T08:00:00Z",
    "logged_via": "voice_conversation",

    "event_type": "daily_log",
    "cycle_phase": "luteal",
    "flow_intensity": null,

    "symptoms": [
        {"symptom": "bloating", "severity": 5},
        {"symptom": "cravings", "severity": 6},
        {"symptom": "fatigue", "severity": 4}
    ],

    "energy_level": 5,
    "mood": "A bit irritable",
    "training_impact": "no_impact",
    "notes": null
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `MenstrualCycleMemory` | 1 | Current cycle state + baselines (via memory route) |
| `MenstrualCycleEvent` | 1 | Today's symptoms |
| `MenstrualCycleEvent` | 1 | Cycle history (90 days, for timeline) |
| `RecoveryAssessment` | 1 (optional) | Today's recovery score |
| `TrainingEvent` | 1 (optional) | Training sessions this cycle |
| `SleepEvent` | 1 (optional) | Recent sleep quality |

**Total: 3-6 queries. All indexed by `user_id` + date.**

---

## All API Endpoints Used

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/modules/menstrual_cycle/memory` | GET | Cycle state + baselines | No (generic memory route) |
| `/v2/modules/menstrual_cycle/events` | GET | Today's symptoms + history | No (auto-generated) |
| `/v2/modules/menstrual_cycle/events` | POST | Log period/symptoms manually | No (auto-generated) |
| `/v2/modules/menstrual_cycle/events/{id}` | PUT | Edit a log | No (auto-generated) |
| `/v2/modules/menstrual_cycle/events/{id}` | DELETE | Delete a log | No (auto-generated) |

**Pending:** A dedicated `POST /v2/menstrual-cycle/log` endpoint (like sleep has) that creates the event AND triggers instant cycle state update. Currently, the instant trigger only works for voice-logged period_start events. For manual logging via the app, the cycle state would update on the next nightly run.

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home widget | "Day 14 · Follicular" + "Period in 5 days" — invisible if not tracking |
| Hero view | Circular/linear phase diagram with day marker |
| Phase descriptions | Training-focused — what each phase means for performance |
| Symptoms | 11 fitness-relevant symptoms with severity, compared to typical baseline |
| Predictions | Simple average of user's own cycle history, no ML |
| Phase detection | Pure math — day in cycle → phase mapping |
| Cross-module data | Recovery score, training sessions, sleep quality — neutral display |
| Symptom trends | Heatmap by phase from baselines |
| Cycle history | Timeline of past cycles with length + duration |
| Privacy | Invisible by default, private patterns, no sharing |
| Manual logging | Via CRUD route for now, dedicated endpoint recommended |
| Queries per screen | 3-6, fast reads |
