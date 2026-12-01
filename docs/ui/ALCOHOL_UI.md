# Alcohol — Complete UI & API Specification

> **What this file is:** The complete specification for the alcohol view — home screen widget, detail screen, recovery impact, and history. Every data field, query, and section specified for direct frontend implementation.
>
> **Key concept:** Alcohol tracking is about **frequency** and **quantity**. Users care about: how many standard drinks today/this week, and how it affects recovery and sleep.

---

## Home Screen Alcohol Widget

### What to display:

| Element | Source | How |
|---|---|---|
| Today's drinks | Today's events | Sum of `total_standard_drinks` across events |
| Display text | Client | "2 drinks today" or "No drinks today" |
| Color | Derived | Green: 0. Yellow: 1-2. Red: 3+ |

### Query for the widget:

```python
events = GET /v2/modules/alcohol/events?start_date={today}&end_date={today}
```

Client sums `total_standard_drinks` across events.

**Total queries: 1.**

### Widget interaction:

Tap → navigates to the full Alcohol Detail Screen.

---

## Full Alcohol Detail Screen

### Data sources:

```
1. GET /v2/modules/alcohol/events?start_date={today}&end_date={today}  → today's events
2. GET /v2/modules/alcohol/events?start_date={7d_ago}&end_date={today} → 7-day history
```

---

## Detail Screen Sections — Field Mapping

### Section 1: Today's Summary

| Element | Source | Computation |
|---|---|---|
| Total standard drinks | Events list | `sum(event.total_standard_drinks)` |
| Drinking events | Events list | Count of events |
| Duration | Events list | `sum(event.duration_hours)` — if available |

**Display:**

```
Today: 2 standard drinks
Duration: 2.5 hours
```

**If no drinks today:** "No alcohol today ✅"

---

### Section 2: Today's Drink Detail

List of all alcohol events today with drink breakdown.

**Per-event display:**

| Element | Source Field | Notes |
|---|---|---|
| Event time | `event_date` | "8:30 PM" |
| Total standard drinks | `total_standard_drinks` | "2 standard drinks" |
| Duration | `duration_hours` | "Over 2.5 hours" |
| Context | `context` | "Social" / "Dinner" / "Celebration" / "Relaxation" |
| Location | `location` | "Bar" / "Restaurant" / "Home" / etc. |
| Logged via | `logged_via` | Voice / manual icon |

**Per-drink item (within event):**

| Element | Source Field | Notes |
|---|---|---|
| Drink type | `drinks[].drink_type` | "Beer" / "Wine" / "Spirits" / "Cocktail" — icon per type |
| Drink name | `drinks[].drink_name` | "IPA", "Cabernet", etc. |
| Quantity | `drinks[].quantity` | "2 pints" |
| Size | `drinks[].size` | "Standard" / "Large" |
| ABV | `drinks[].abv_percent` | "5.2%" — if specified |

**Drink type icons:**
- `beer` → beer mug
- `wine` → wine glass
- `spirits` → tumbler
- `cocktail` → cocktail glass
- `other` → generic glass

---

### Section 3: Next-Day Effects

If the user has reported next-day effects, display them.

| Element | Source Field | Notes |
|---|---|---|
| Hangover severity | `next_day_effects.hangover_severity` | 1-10 scale |
| Sleep impact | `next_day_effects.sleep_impact` | Free text |
| Training impact | `next_day_effects.training_impact` | Free text |
| Intoxication level | `intoxication_level` | "Sober" / "Tipsy" / "Drunk" / "Very Drunk" |

**Only displayed if any of these fields are set.** Typically logged the next day via voice conversation.

---

### Section 4: Weekly Summary

**Query (already fetched for history):**

```python
week_events = GET /v2/modules/alcohol/events?start_date={7d_ago}&end_date={today}
```

**Client computation:**

| Element | Computation | Notes |
|---|---|---|
| Days with drinks | Count unique dates with events | "3 of 7 days" |
| Total standard drinks | Sum across all events | "8 standard drinks this week" |
| Average per drinking day | Total / days with drinks | "2.7 per session" |

**Display:** Bar chart — one bar per day, height = standard drinks. Days with 0 drinks = no bar.

---

### Section 5: Recovery Impact

Cross-reference with recovery data to show how alcohol affects recovery scores.

**Query (optional — only if recovery assessment exists):**

```python
# Check if today has a recovery assessment
assessment = db["RecoveryAssessment"].find_one({
    "user_id": user_id,
    "assessment_date": {"$gte": today_start, "$lte": today_end},
})
```

**Display:** If recovery data available and alcohol was logged yesterday:
- "Recovery score today: 45 (yesterday you had 3 drinks)"
- Not coaching — just showing the data side by side

**If no recovery data:** Don't show this section.

---

## Complete API Response Structure — Alcohol Event

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "alcohol",
    "event_date": "2026-03-27T20:30:00Z",
    "logged_via": "voice_conversation",

    "drinks": [
        {
            "drink_type": "beer",
            "drink_name": "IPA",
            "quantity": "2",
            "size": "pint",
            "abv_percent": 6.5
        },
        {
            "drink_type": "spirits",
            "drink_name": "Whiskey",
            "quantity": "1",
            "size": "standard",
            "abv_percent": 40.0
        }
    ],

    "total_standard_drinks": 3.5,
    "duration_hours": 3.0,

    "context": "social",
    "location": "bar",
    "intoxication_level": "tipsy",

    "next_day_effects": {
        "hangover_severity": 3,
        "sleep_impact": "Woke up twice, restless",
        "training_impact": "Skipped morning workout"
    },

    "notes": "Night out with friends"
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `AlcoholEvent` | 1 | Today's events |
| `AlcoholEvent` | 1 | 7-day history |
| `RecoveryAssessment` | 1 (optional) | Recovery impact correlation |

**Total: 2-3 queries.**

---

## All API Endpoints Used

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/modules/alcohol/events` | GET | Today's + history events | No (auto-generated) |

**All endpoints already exist. Zero new backend work needed.**

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home widget | "2 drinks today" — standard drink count |
| Hero view | Today's total drinks, duration, context |
| Drink detail | Per-drink breakdown with type icons, ABV |
| Next-day effects | Show if reported — hangover, sleep/training impact |
| Weekly view | Bar chart by day, average per session |
| Recovery correlation | Side-by-side display if recovery data available |
| New endpoints needed | 0 — all auto-generated CRUD routes |
| Queries per screen | 2-3, fast reads |
