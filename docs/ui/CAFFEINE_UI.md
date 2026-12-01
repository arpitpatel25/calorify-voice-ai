# Caffeine — Complete UI & API Specification

> **What this file is:** The complete specification for the caffeine view — home screen widget, detail screen with timeline, sleep impact, and history. Every data field, query, and section specified for direct frontend implementation.
>
> **Key concept:** Caffeine tracking is about **timing** and **quantity**. Users care about: how many today, when was the last one, and how close to bedtime.

---

## Home Screen Caffeine Widget

### What to display:

| Element | Source | How |
|---|---|---|
| Today's count | Today's events | Count of caffeine events today |
| Display text | Client | "2 coffees today" or "No caffeine today" |
| Last caffeine time | Latest event | Time extracted from latest event's `event_date` or `time_consumed` |
| Color | Derived | Green: 0-2 and >6h before usual bedtime. Yellow: 3-4 or 4-6h before bed. Red: 5+ or <4h before bed |

### Query for the widget:

```python
# ONE query — today's caffeine events
events = GET /v2/modules/caffeine/events?start_date={today}&end_date={today}
```

Client counts events and finds the latest time. Bedtime comparison uses `CaffeineMemory.baselines.late_caffeine_threshold` if available, or defaults to 6h rule.

**Total queries: 1.**

### Widget interaction:

Tap → navigates to the full Caffeine Detail Screen.

---

## Full Caffeine Detail Screen

### Data sources:

```
1. GET /v2/modules/caffeine/events?start_date={today}&end_date={today}  → today's events
2. GET /v2/modules/caffeine/memory                                       → baselines (optional)
3. GET /v2/modules/caffeine/events?start_date={7d_ago}&end_date={today}  → 7-day history (for trend)
```

---

## Detail Screen Sections — Field Mapping

### Section 1: Today's Summary

| Element | Source | Computation |
|---|---|---|
| Total caffeine events | Events list | Count |
| Total caffeine mg | Events list | `sum(event.caffeine_mg for event in today_events)` — if available |
| Last caffeine time | Latest event | `time_consumed` or time from `event_date` |
| Hours since last | Client computed | `now - last_caffeine_time` |
| Time until "safe" for sleep | Client computed | `late_caffeine_threshold - last_caffeine_time` or `bedtime - 6h - last_caffeine_time` |

**Display:**

```
Today: 3 coffees (450mg total)
Last: 2:30 PM (5 hours ago)
Safe for sleep: ✅ past your 4 PM cutoff
```

---

### Section 2: Today's Caffeine Timeline

Chronological list of all caffeine events today.

**Per-event display:**

| Element | Source Field | Notes |
|---|---|---|
| Time | `time_consumed` or `event_date` | "8:15 AM" |
| Source | `source` | "Coffee" / "Espresso" / "Tea" / "Energy Drink" / "Pre-workout" / "Soda" — icon per type |
| Drink name | `drink_name` | "Americano", "Green Tea", etc. — if specified |
| Size | `size` | "Medium" — small/medium/large/xl |
| Caffeine mg | `caffeine_mg` | "150mg" — if available |
| Effects (if reported) | `energy_boost`, `jitters`, `crash_later` | "Energy: 7/10", "Jitters: yes" |
| Logged via | `logged_via` | Voice / manual icon |

**Source icons:**
- `coffee` → coffee cup
- `espresso` → espresso shot
- `tea` → tea cup
- `energy_drink` → can
- `pre_workout` → shaker
- `soda` → glass
- `other` → generic cup

---

### Section 3: Sleep Impact

If the user has logged sleep today, show how caffeine relates to sleep.

**Data needed:** Last caffeine event time + user's bedtime (from today's SleepEvent or `CaffeineMemory.baselines.late_caffeine_threshold`).

| Element | Source | Computation |
|---|---|---|
| Last caffeine to bedtime gap | Client computed | `bedtime - last_caffeine_time` |
| Status | Client computed | Green: >6h. Yellow: 4-6h. Red: <4h |
| Late caffeine threshold | `CaffeineMemory.baselines.late_caffeine_threshold` | User's personal cutoff time |

**Display:** "Last caffeine was 6.5h before bed ✅" or "⚠️ Caffeine at 8 PM — only 3h before bed"

**If no sleep data:** "Log your sleep to see caffeine's impact on rest"

---

### Section 4: 7-Day Trend

**Query:**

```python
week_events = GET /v2/modules/caffeine/events?start_date={7d_ago}&end_date={today}
```

**Client groups by date:**

| Element | Computation | Notes |
|---|---|---|
| Per-day count | Group events by date, count per day | Bar chart |
| Per-day total mg | Sum `caffeine_mg` per day | If available |
| Average | Total events / days with data | "Avg: 2.3 per day" |

**Display:** Bar chart — one bar per day, height = count (or mg if tracked). Color by count (green 1-2, yellow 3-4, red 5+).

**Missing days:** Zero bar — no caffeine logged.

---

## Complete API Response Structure — Caffeine Event

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "caffeine",
    "event_date": "2026-03-27T08:15:00Z",
    "logged_via": "voice_conversation",

    "source": "coffee",
    "drink_name": "Americano",
    "caffeine_mg": 150.0,
    "size": "medium",
    "time_consumed": "8:15 AM",

    "energy_boost": 7,
    "jitters": false,
    "crash_later": null,

    "notes": null
}
```

### Memory Response:

```
GET /v2/modules/caffeine/memory

{
    "available": true,
    "memory": {
        "user_id": "user_123",
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "8:00 AM",
            "late_caffeine_threshold": "4:00 PM"
        },
        "templates": {
            "morning_caffeine": [
                {
                    "source": "coffee",
                    "usual_time": "8:00 AM",
                    "frequency_14d": 13,
                    "status": "active"
                }
            ],
            "afternoon_caffeine": [
                {
                    "source": "coffee",
                    "usual_time": "1:30 PM",
                    "frequency_14d": 8,
                    "status": "active"
                }
            ],
            "evening_caffeine": []
        }
    }
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `CaffeineEvent` | 1 | Today's caffeine events |
| `CaffeineMemory` | 1 | Baselines (late threshold, typical times) |
| `CaffeineEvent` | 1 (optional) | 7-day history for trend |

**Total: 2-3 queries.**

---

## All API Endpoints Used

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/modules/caffeine/events` | GET | Today's + history events | No (auto-generated) |
| `/v2/modules/caffeine/memory` | GET | Baselines and templates | **Yes (generic memory route)** |

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home widget | "2 coffees today" — count + last time |
| Hero view | Today's summary — count, total mg, last caffeine, safe-for-sleep status |
| Timeline | Chronological list with source icons, size, mg |
| Sleep impact | Gap between last caffeine and bedtime — color-coded |
| Trend | 7-day bar chart by count or mg |
| New endpoints needed | 0 (generic memory route from supplements covers this) |
| Queries per screen | 2-3, fast reads |
