# Supplements — Complete UI & API Specification

> **What this file is:** The complete specification for the supplements view — home screen widget, daily checklist screen, adherence history. Every data field, query, and section specified for direct frontend implementation.
>
> **Key concept:** The supplements screen is a daily **checklist** — what the user plans to take (baseline from memory) vs what they actually took today (events). Client cross-references the two lists.

---

## Home Screen Supplements Widget

### What to display:

A compact widget showing today's supplement adherence.

| Element | Source | How |
|---|---|---|
| Taken count | Today's events | Count of unique supplement names across today's events |
| Planned count | Supplements memory | Count of `usual_supplements` where `status == "active"` |
| Adherence text | Client computed | "3/5 supplements taken" |
| Color | Derived | Green: all taken. Yellow: some taken. Grey: none taken |

### Queries for the widget:

```python
# Query 1: Today's supplement events
today_events = GET /v2/modules/supplements/events?start_date={today}&end_date={today}

# Query 2: User's supplement plan (baseline)
memory = GET /v2/modules/supplements/memory
```

**Client computation:** Count active supplements from memory, count taken today from events, display ratio.

**Total queries: 2.**

### Widget interaction:

Tap → navigates to the full Supplements Detail Screen.

---

## Full Supplements Detail Screen

### Data sources:

```
1. GET /v2/modules/supplements/memory              → supplement plan (baselines + stacks)
2. GET /v2/modules/supplements/events?start_date=today  → today's logged supplements
```

---

## Detail Screen Sections — Field Mapping

### Section 1: Daily Checklist (Hero)

The main view — user's planned supplements with checkmarks for what's been taken today.

**Building the checklist:**

```python
# From memory.templates.usual_supplements (active only)
planned = [s for s in memory["templates"]["usual_supplements"] if s["status"] == "active"]

# From today's events — flatten all supplements_taken
taken_today = set()
for event in today_events:
    for supp in event["supplements_taken"]:
        if supp["taken"]:
            taken_today.add(supp["supplement_name"].lower())

# Build checklist
checklist = []
for supp in planned:
    checklist.append({
        "name": supp["supplement_name"],
        "dosage": supp["typical_dosage"],
        "timing": supp["typical_timing"],
        "taken": supp["supplement_name"].lower() in taken_today,
    })
```

**Per-supplement display:**

| Element | Source | Notes |
|---|---|---|
| Supplement name | `usual_supplements[].supplement_name` | "Creatine", "Vitamin D", etc. |
| Dosage | `usual_supplements[].typical_dosage` | "5g", "2000 IU", etc. |
| Timing | `usual_supplements[].typical_timing` | "morning", "pre_workout", etc. Badge |
| Taken today | Client computed | Checkmark if name found in today's events |
| Frequency | `usual_supplements[].frequency_14d` | "12/14 days" — adherence rate |

**Grouping by timing stack:**

```
Morning Stack:
  ✅ Creatine 5g
  ✅ Vitamin D 2000 IU
  ☐  Fish Oil 1000mg

Pre-Workout Stack:
  ☐  Caffeine 200mg

Post-Workout:
  ✅ Whey Protein 30g (25g protein)
```

Use `memory.templates.morning_stack`, `pre_workout_stack`, `night_stack` for grouping. Supplements not in any stack go under "Other".

**If no plan exists (new user):** Show "Your supplement routine will appear here as you log supplements over time."

**Computation:** Client-side name matching between memory and events. No backend computation.

---

### Section 2: Today's Log Detail

Expandable section showing the actual supplement events logged today — when, what dosage, any notes.

**Per-event display:**

| Element | Source Field | Notes |
|---|---|---|
| Supplement name | `supplements_taken[].supplement_name` | Each item in the event |
| Dosage | `supplements_taken[].dosage` | What they actually took |
| Brand | `supplements_taken[].brand` | If specified |
| Timing | `supplements_taken[].timing` | When taken |
| Protein content | `supplements_taken[].protein_g` | "25g protein" — for protein supplements |
| Taken flag | `supplements_taken[].taken` | Should be true (false = explicitly skipped) |
| Event time | `event_date` | When this was logged |
| Logged via | `logged_via` | Voice / manual icon |
| Notes | `adherence_notes` or `notes` | Free text |

---

### Section 3: Adherence History

How consistently the user has taken their supplements over the past 7-14 days.

**Query:**

```python
history_events = GET /v2/modules/supplements/events?start_date={14d_ago}&end_date={today}
```

**Client computation:**

For each day in the range:
1. Get that day's supplement events
2. Count unique supplement names taken
3. Compare against planned count (active supplements from memory)
4. Result: adherence percentage per day

**Display:** Calendar or bar view. Each day shows a dot or bar:
- Green: 100% taken
- Yellow: some taken
- Red: none taken
- Grey: no data

**Summary stat:** "You've taken all supplements on 10 of the last 14 days (71%)"

---

## Date Navigation

User can view any date's supplements.

**Queries adjust to selected date** for events. Memory (the plan) stays the same — it's the current baseline.

---

## Complete API Response Structures

### Memory Response:

```
GET /v2/modules/supplements/memory

{
    "available": true,
    "memory": {
        "user_id": "user_123",
        "module": "supplements",
        "templates": {
            "usual_supplements": [
                {
                    "supplement_name": "Creatine",
                    "typical_dosage": "5g",
                    "typical_timing": "morning",
                    "last_taken": "2026-03-26T08:00:00Z",
                    "frequency_14d": 13,
                    "status": "active"
                },
                {
                    "supplement_name": "Vitamin D",
                    "typical_dosage": "2000 IU",
                    "typical_timing": "morning",
                    "last_taken": "2026-03-26T08:00:00Z",
                    "frequency_14d": 12,
                    "status": "active"
                },
                {
                    "supplement_name": "Whey Protein",
                    "typical_dosage": "1 scoop (30g)",
                    "typical_timing": "post_workout",
                    "last_taken": "2026-03-25T18:00:00Z",
                    "frequency_14d": 8,
                    "status": "active"
                }
            ],
            "morning_stack": ["Creatine", "Vitamin D", "Fish Oil"],
            "pre_workout_stack": [],
            "night_stack": ["Magnesium"]
        }
    }
}
```

### Event Response:

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "supplements",
    "event_date": "2026-03-27T08:15:00Z",
    "logged_via": "voice_conversation",
    "supplements_taken": [
        {
            "supplement_name": "Creatine",
            "dosage": "5g",
            "brand": null,
            "timing": "morning",
            "taken": true,
            "protein_g": null
        },
        {
            "supplement_name": "Whey Protein",
            "dosage": "1 scoop",
            "brand": "ON Gold Standard",
            "timing": "post_workout",
            "taken": true,
            "protein_g": 25.0
        }
    ],
    "adherence_notes": null,
    "notes": null
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `SupplementsMemory` | 1 | Supplement plan (usual supplements, stacks) |
| `SupplementEvent` | 1 | Today's logged supplements |
| `SupplementEvent` | 1 (optional) | 14-day history for adherence chart |

**Total: 2-3 queries. All indexed by `user_id` + date.**

---

## All API Endpoints Used

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/modules/supplements/memory` | GET | Supplement plan/baseline | **Yes (generic memory route)** |
| `/v2/modules/supplements/events` | GET | Today's logged supplements | No (auto-generated) |

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home widget | "3/5 supplements taken" — count vs plan |
| Hero view | Daily checklist grouped by timing stack |
| Checklist logic | Client cross-references memory (plan) with events (taken) |
| Plan source | `SupplementsMemory.templates.usual_supplements` (auto-built by nightly job) |
| Grouping | By stack (morning, pre-workout, night, other) |
| Adherence history | Calendar/bar view, colored by completion |
| New endpoints needed | 1 — generic memory route (serves all modules) |
| Queries per screen | 2-3, fast reads |
