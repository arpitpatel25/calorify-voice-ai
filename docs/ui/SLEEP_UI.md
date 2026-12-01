# Sleep — Complete UI & API Specification

> **What this file is:** The complete specification for the sleep view — home screen card, detail screen, manual logging, impact factors, and history. Every data field, every query, every section specified for direct API implementation.
>
> **Key advantage:** Sleep data is in the `SleepEvent` collection. Impact factors come from other module collections with simple date-filtered queries. No LLM at query time.

---

## Home Screen Sleep Card

### What to display:

| Element | Source | How |
|---|---|---|
| Last night's duration | `SleepEvent` | `duration_hours` — "7.5h" |
| Sleep quality | `SleepEvent` | `sleep_quality` — "7/10" |
| Restfulness word | `SleepEvent` | `restfulness` — "Rested" / "Tired" / etc. |
| Color indicator | Derived | Green (quality 7+), Yellow (5-6), Red (<5) |

### Query for the card:

```python
# ONE query — last night's sleep
sleep = db["SleepEvent"].find_one(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "nap": {"$ne": True},  # Main sleep only, not naps
        "deleted": False,
    },
    sort=[("event_date", -1)],
)

if sleep is None:
    return {
        "available": False,
        "prompt": "Log your sleep to see today's recovery",
        "action": "log_sleep",  # Frontend shows "Log Sleep" button
    }

card = {
    "available": True,
    "duration_hours": sleep.get("duration_hours"),
    "sleep_quality": sleep.get("sleep_quality"),
    "restfulness": sleep.get("restfulness"),
}
```

**If no sleep logged:** Show a prompt card — "Log your sleep" with a tap action that opens the sleep logging form. This is critical because sleep gates the recovery assessment.

**Total queries: 1.**

### Card interaction:

Tap → navigates to the full Sleep Detail Screen.

---

## Full Sleep Detail Screen

### Data sources:

The screen needs **2-6 API calls** depending on what impact factors exist:

```
1. GET /v2/modules/sleep/events?start_date=<today>&end_date=<today>  → today's sleep events
2. GET /v2/modules/sleep/events?start_date=<7d_ago>&end_date=<today> → 7-day history (for trend)
3-6. Impact factor queries (simple date-filtered reads from other collections)
```

---

## Detail Screen Sections — Field Mapping

### Section 1: Sleep Summary (Hero)

The main sleep metrics for last night, displayed prominently.

| Element | Source Field | Notes |
|---|---|---|
| Duration | `duration_hours` | "7.5 hours" — large number |
| Quality | `sleep_quality` | "7/10" — with color (green 7+, yellow 5-6, red <5) |
| Restfulness | `restfulness` | Word: "Rested", "Tired", etc. |
| Bedtime | `bedtime` | "11:30 PM" |
| Wake time | `wake_time` | "7:00 AM" |
| Time to fall asleep | `time_to_fall_asleep_minutes` | "15 min to fall asleep" — only show if set |
| Deep sleep quality | `deep_sleep_quality` | "Good" / "Average" / "Poor" — only show if set |

**Visual:** Duration as a large arc/bar, quality as a score badge, bed/wake times as a timeline.

**If nap is also logged:** Show separately below main sleep — "Nap: 30 min at 2:00 PM".

**Computation:** None. Direct read from SleepEvent.

---

### Section 2: Disruptions

Only displayed if `disruptions` list is non-empty or `total_disruptions > 0`.

| Element | Source Field | Notes |
|---|---|---|
| Total disruptions count | `total_disruptions` | "Woke up 2 times" |
| Disruption list | `disruptions[]` | Each with type, time, duration |

**Per-disruption display:**

| Element | Source Field | Notes |
|---|---|---|
| Type | `disruptions[].type` | "Bathroom", "Noise", "Pain", etc. Icon per type |
| Time | `disruptions[].time` | "3:15 AM" |
| Duration | `disruptions[].duration_minutes` | "10 min" — only show if set |
| Notes | `disruptions[].notes` | Free text |

**Disruption type icons:**
- `woke_up` → alarm icon
- `bathroom` → water drop
- `noise` → speaker
- `temperature` → thermometer
- `pain` → body icon
- `anxiety` → brain icon
- `partner` / `pet` / `child` → people icon
- `other` → generic dot

**Computation:** None. Direct read.

---

### Section 3: Sleep Environment

Only displayed if any environment field is set.

| Element | Source Field | Notes |
|---|---|---|
| Room temperature | `environment.room_temperature` | "Comfortable" / "Too hot" / "Too cold" |
| Darkness | `environment.darkness` | "Very dark" / "Somewhat dark" / "Too bright" |
| Noise level | `environment.noise_level` | "Quiet" / "Some noise" / "Noisy" |
| Bed comfort | `environment.bed_comfort` | "Comfortable" / "Okay" / "Uncomfortable" |
| Screen before bed | `environment.screen_before_bed` | "Yes" / "No" |
| Screen time | `environment.screen_minutes_before_bed` | "45 min of screen before bed" |

**Display:** Horizontal pill badges or icon row. Color-code: green for good (dark, quiet, comfortable), yellow/red for suboptimal.

**Computation:** None. Direct read.

---

### Section 4: What May Have Affected Your Sleep

Cross-references other module data from the same day. **Pure data display — not coaching.** User draws their own conclusions.

Each factor is a single query on another collection, filtered to today's events before bedtime.

#### 4a: Last Caffeine

**Query:**

```python
bedtime_str = sleep_event.get("bedtime")  # e.g., "11:30 PM"
# Convert to datetime for comparison, or just fetch latest caffeine event today

last_caffeine = db["CaffeineEvent"].find_one(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "deleted": False,
    },
    sort=[("event_date", -1)],
)
```

| Element | Source | Computation |
|---|---|---|
| Last caffeine time | `CaffeineEvent.event_date` or `time_consumed` | Extract time |
| Hours before bed | Client computed | `bedtime - caffeine_time` |
| Source | `CaffeineEvent.source` | "Coffee" / "Tea" / "Pre-workout" |
| Caffeine mg | `CaffeineEvent.caffeine_mg` | "200mg" — if available |
| Status color | Client computed | Green: >6h before bed. Yellow: 4-6h. Red: <4h |

**Today's total caffeine count:**

```python
caffeine_count = db["CaffeineEvent"].count_documents(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "deleted": False,
    },
)
```

**Display:** "☕ Last caffeine: 4:30 PM (6.5h before bed) ✅" or "☕ 3 coffees today, last at 8 PM (3h before bed) ⚠️"

**If no caffeine today:** "☕ No caffeine today ✅"

#### 4b: Last Meal

**Query:**

```python
last_meal = db["CalorieEvent"].find_one(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "module": "nutrition",
        "deleted": False,
    },
    sort=[("event_date", -1)],
)
```

| Element | Source | Computation |
|---|---|---|
| Last meal time | `CalorieEvent.event_date` or `meal_time` | Extract time |
| Hours before bed | Client computed | `bedtime - meal_time` |
| Meal name | `CalorieEvent.meal_name` | "Grilled Chicken with Rice" |
| Status color | Client computed | Green: >3h before bed. Yellow: 2-3h. Red: <2h |

**Display:** "🍽️ Last meal: 9:15 PM — Grilled Chicken (2h before bed) ⚠️"

**If no meals today:** "🍽️ No meals logged today"

#### 4c: Alcohol

**Query:**

```python
alcohol_events = list(db["AlcoholEvent"].find(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "deleted": False,
    },
))
```

| Element | Source | Computation |
|---|---|---|
| Drinks today | Sum of `total_standard_drinks` across events | "2 standard drinks" |
| Status color | Derived | Green: 0 drinks. Yellow: 1-2. Red: 3+ |

**Display:** "🍺 2 drinks today ⚠️" or "🍺 No alcohol today ✅"

**If no alcohol events:** "🍺 No alcohol today ✅"

#### 4d: Training

**Query:**

```python
last_training = db["TrainingEvent"].find_one(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "deleted": False,
    },
    sort=[("event_date", -1)],
)
```

| Element | Source | Computation |
|---|---|---|
| Training time | `TrainingEvent.event_date` | Extract time |
| Hours before bed | Client computed | `bedtime - training_time` |
| Session name | `TrainingEvent.training_name` | "Push Day A" |
| Status color | Client computed | Green: >3h before bed. Yellow: 2-3h. Red: <2h |

**Display:** "🏋️ Push Day A at 7:00 PM (4.5h before bed) ✅"

**If no training today:** Don't show this factor at all.

#### 4e: Stress

**Query:**

```python
stress_event = db["MentalStateEvent"].find_one(
    {
        "user_id": user_id,
        "event_date": {"$gte": today_start, "$lte": today_end},
        "deleted": False,
    },
    sort=[("event_date", -1)],
)
```

| Element | Source | Computation |
|---|---|---|
| Stress level | `MentalStateEvent.stress_level` | "7/10" |
| Status color | Derived | Green: 1-3. Yellow: 4-6. Red: 7+ |

**Display:** "🧠 Stress: 7/10 ⚠️"

**If no stress data today:** Don't show this factor at all.

#### Impact factors — summary

| Factor | Collection | Queries | Condition to show |
|---|---|---|---|
| Caffeine | `CaffeineEvent` | 1-2 | Always (show "none" if empty) |
| Last meal | `CalorieEvent` | 1 | Always (show "none" if empty) |
| Alcohol | `AlcoholEvent` | 1 | Always (show "none" if empty) |
| Training | `TrainingEvent` | 1 | Only if trained today |
| Stress | `MentalStateEvent` | 1 | Only if logged today |

**Total impact factor queries: 4-6.** All indexed by `user_id` + `event_date`. Fast reads.

**Important:** These are presented as neutral observations, not judgments. The data speaks for itself — "Last caffeine 3h before bed" lets the user connect the dots. We don't say "caffeine ruined your sleep."

---

### Section 5: Sleep Trend (7-14 Days)

**Query:**

```python
trend_events = list(db["SleepEvent"].find(
    {
        "user_id": user_id,
        "event_date": {"$gte": cutoff_date, "$lte": today_end},
        "nap": {"$ne": True},
        "deleted": False,
    },
    {
        "event_date": 1,
        "duration_hours": 1,
        "sleep_quality": 1,
        "restfulness": 1,
    },
    sort=[("event_date", 1)],
))
```

**Display:** Dual-axis chart or stacked view:
- **Bar chart:** Duration per night (bars) — color coded by quality (green/yellow/red)
- **Line overlay:** Quality score (1-10) across days

**Per-day data point:**

| Element | Source Field | Notes |
|---|---|---|
| Date | `event_date` | X-axis label — "Mon", "Tue", etc. |
| Duration | `duration_hours` | Bar height |
| Quality | `sleep_quality` | Line point + bar color |
| Restfulness | `restfulness` | Tooltip on tap |

**Missing days:** Grey placeholder — "No data". Never fake data.

**Computation:** None. Direct read, client renders.

---

### Section 6: Naps

Only displayed if any nap events exist today.

**Query (already fetched in Section 1's events query):**

```python
naps = [e for e in today_events if e.get("nap") is True]
```

| Element | Source Field | Notes |
|---|---|---|
| Nap duration | `duration_hours` | "30 min nap" |
| Nap time | `event_date` | "2:00 PM" |
| Notes | `notes` | Free text |

**Display:** Small card(s) below the main sleep summary.

---

### Section 7: Notes

Only displayed if `notes` is set on the main sleep event.

| Element | Source Field | Notes |
|---|---|---|
| User notes | `notes` | "Woke up once around 3am, couldn't fall back asleep for 20 min" |

---

## Manual Sleep Logging

### From the sleep screen:

If no sleep is logged today, the entire screen shows a logging prompt instead of data.

**Prompt:** "How did you sleep last night?" with the logging form.

**Also accessible from:** Home screen card prompt, floating action button, or direct navigation.

### Logging form fields:

| Field | Input Type | Required | API Field |
|---|---|---|---|
| Duration | Number stepper (hours + minutes) | Yes (or bed/wake) | `duration_hours` |
| Quality | Slider or 1-10 picker | Recommended | `sleep_quality` |
| Bedtime | Time picker | Optional | `bedtime` |
| Wake time | Time picker | Optional | `wake_time` |
| How rested | 5-option selector | Optional | `restfulness` |
| Time to fall asleep | Number (minutes) | Optional | `time_to_fall_asleep_minutes` |
| Was this a nap? | Toggle | Optional | `nap` |
| Notes | Text field | Optional | `notes` |

**Smart defaults:**
- If user provides bedtime + wake time but not duration, client calculates duration automatically
- If user provides only duration, that's sufficient
- Quality defaults to no selection (null)

### API call:

```
POST /v2/sleep/log
Content-Type: application/json

{
    "duration_hours": 7.5,
    "sleep_quality": 7,
    "bedtime": "11:30 PM",
    "wake_time": "7:00 AM",
    "restfulness": "rested",
    "time_to_fall_asleep_minutes": 15,
    "nap": false,
    "notes": "Slept well, one brief disruption"
}
```

### Response:

```json
{
    "event_id": "6601abc...",
    "status": "created",
    "recovery_triggered": true,
    "recovery": {
        "bank_score": 72,
        "bank_state": "moderate",
        "readiness": "Upper body fresh — good day for pressing movements"
    }
}
```

**After logging:**
1. Sleep screen populates with the logged data
2. If `recovery_triggered == true`, show a brief toast or banner: "Recovery score: 72 — Moderate" with a link to the recovery screen
3. Home screen recovery card also becomes available

### Edit sleep:

User taps edit on the sleep summary → same form, pre-filled with existing values.

```
PUT /v2/modules/sleep/events/{event_id}
Content-Type: application/json

{
    "updates": {
        "duration_hours": 8.0,
        "sleep_quality": 8,
        "notes": "Actually slept better than I thought"
    }
}
```

### Delete sleep:

```
DELETE /v2/modules/sleep/events/{event_id}
```

**Warning:** "Deleting this sleep log will also remove today's recovery assessment. Are you sure?"

---

## Date Navigation

User can view sleep for any date.

**How:** Date picker or swipe left/right.

**Queries change to the selected date.** Impact factors also query for that date. Trend always shows the 7-14 days ending on the selected date.

---

## Complete API Response Structure — Sleep Event

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "sleep",
    "event_date": "2026-03-27T07:00:00Z",
    "logged_via": "manual",

    "duration_hours": 7.5,
    "sleep_quality": 7,
    "bedtime": "11:30 PM",
    "wake_time": "7:00 AM",
    "time_to_fall_asleep_minutes": 15,

    "restfulness": "rested",
    "deep_sleep_quality": "good",

    "disruptions": [
        {
            "type": "bathroom",
            "time": "3:15 AM",
            "duration_minutes": 5,
            "notes": null
        }
    ],
    "total_disruptions": 1,

    "environment": {
        "room_temperature": "comfortable",
        "darkness": "very_dark",
        "noise_level": "quiet",
        "bed_comfort": "comfortable",
        "screen_before_bed": true,
        "screen_minutes_before_bed": 30
    },

    "nap": false,
    "notes": "Good night overall, one bathroom break"
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `SleepEvent` | 1 | Today's sleep (main + naps) |
| `SleepEvent` | 1 | 7-14 day trend |
| `CaffeineEvent` | 1-2 | Last caffeine + count |
| `CalorieEvent` | 1 | Last meal timing |
| `AlcoholEvent` | 1 | Drinks today |
| `TrainingEvent` | 1 | Last training session |
| `MentalStateEvent` | 1 | Stress level |

**Total: 7-8 queries. All indexed by `user_id` + `event_date`. Should complete in <30ms combined.**

No LLM calls. No computation. Pure reads + client-side time math for "hours before bed."

---

## All API Endpoints Used by Sleep Screen

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/sleep/log` | POST | Manual sleep logging + recovery trigger | No (built) |
| `/v2/modules/sleep/events` | GET | Today's events + trend history (CRUD route) | No (auto-generated) |
| `/v2/modules/sleep/events/{id}` | PUT | Edit a sleep log | No (auto-generated) |
| `/v2/modules/sleep/events/{id}` | DELETE | Delete a sleep log | No (auto-generated) |
| `/v2/modules/caffeine/events` | GET | Caffeine events for impact factors | No (auto-generated) |
| `/v2/modules/nutrition/events` | GET | Last meal for impact factors | No (auto-generated) |
| `/v2/modules/alcohol/events` | GET | Alcohol events for impact factors | No (auto-generated) |
| `/v2/modules/training/events` | GET | Training events for impact factors | No (auto-generated) |
| `/v2/modules/mental_state/events` | GET | Stress for impact factors | No (auto-generated) |

**All endpoints already exist. Zero new backend work needed for the sleep UI.**

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home screen card | Duration + quality + restfulness, or log prompt if none |
| Hero metrics | Duration (large) + quality score + bed/wake times |
| Impact factors | Caffeine, last meal, alcohol, training, stress — neutral data display |
| Impact factor source | Simple date-filtered queries on other collections |
| Impact factor presentation | "What may have affected your sleep" — user draws conclusions |
| Trend chart | 7-14 day bars (duration) with quality color + line overlay |
| Disruptions | Show if any — type icon + time + duration |
| Environment | Show if any — pill badges, color-coded |
| Naps | Separate small cards below main sleep |
| Manual logging | Dedicated form with duration, quality, bed/wake, restfulness |
| Recovery trigger | Auto-triggered after main sleep log (not naps) |
| Recovery result | Shown inline in API response + toast notification |
| Date navigation | Any date viewable, queries adjust |
| New endpoints needed | Zero — all already built |
| Queries per screen | 7-8 total, <30ms expected |
