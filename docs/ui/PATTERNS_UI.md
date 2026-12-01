# Patterns — Complete UI & API Specification

> **What this file is:** The complete specification for how patterns are presented — active cards on the home screen and the pattern library tab. Every data field, every query, every section specified for direct API implementation.
>
> **Philosophy reference:** See `docs/PATTERNS_PHILOSOPHY.md` for WHY patterns exist.
> **Schema reference:** See `calorify-backend-architecture/04_PATTERN_SCHEMAS.md` for the data model.

---

## Two Modes of Pattern Visibility

1. **Active Pattern Cards (Home Screen)** — real-time, contextual, about what's happening NOW
2. **Pattern Library (Own Navigation Tab)** — the user's personal health playbook, browsable anytime

---

## Active Pattern Cards (Home Screen)

### What triggers a card:

A card appears when a pattern has an active tracking instance in `UserActivePatterns` with `status = "tracking"`.

### API Endpoint:

```
GET /v2/patterns/active
```

### Query:

```python
def get_active_pattern_cards(user_id):
    """Fetch all active pattern instances with parent pattern details."""

    # Step 1: Get user's active patterns document
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})

    if not active_doc:
        return {"cards": []}

    # Step 2: Filter to tracking instances only
    tracking_instances = [
        inst for inst in active_doc.get("active_patterns", [])
        if inst.get("status") == "tracking"
    ]

    if not tracking_instances:
        return {"cards": []}

    # Step 3: Fetch parent pattern details for each instance
    cards = []
    for instance in tracking_instances:
        pattern = db["Pattern"].find_one(
            {"pattern_id": instance["pattern_id"]},
            {
                "pattern_name": 1,
                "pattern_description": 1,
                "pattern_type": 1,
                "confidence": 1,
                "statistics.times_confirmed": 1,
                "statistics.times_detected": 1,
                "statistics.confirmation_rate": 1,
                "suggestion_text": 1,
                "encouragement_text": 1,
                "warning_text": 1,
                "insight_text": 1,
                "intervention_type": 1,
                "simple_direct_data": 1,
                "multi_day_sequence_data": 1,
                "supporting_evidence": 1,
            },
        )

        if pattern:
            cards.append({
                "instance": instance,
                "pattern": pattern,
            })

    return {"cards": cards}
```

### Card Content — What to display:

| Element | Source | Field Path |
|---|---|---|
| Pattern name | `Pattern` | `pattern_name` |
| One-sentence summary | Composed | "You had caffeine at 5pm. This has affected your sleep {confirmed} of {detected} times." |
| Suggestion/countermeasure | `Pattern` | `suggestion_text` or `encouragement_text` (based on `intervention_type`) |
| Tracking status | `ActivePatternInstance` | `status` + `relevance_window.current_day` / `total_days` |
| Confirmation rate | `Pattern` | `statistics.times_confirmed` / `statistics.times_detected` |
| Trigger detail | `ActivePatternInstance` | `daily_logs[0].notes` — what triggered it |

**Composing the one-sentence summary (code, no LLM):**

```python
def compose_card_summary(pattern, instance):
    """Build the one-line card text from pattern + instance data."""

    confirmed = pattern.get("statistics", {}).get("times_confirmed", 0)
    detected = pattern.get("statistics", {}).get("times_detected", 0)

    # Get what triggered it from the first daily log
    trigger_note = ""
    logs = instance.get("daily_logs", [])
    if logs:
        trigger_note = logs[0].get("notes", "")

    if trigger_note:
        summary = f"{trigger_note}. This has affected your outcome {confirmed} of {detected} times."
    else:
        name = pattern.get("pattern_name", "")
        summary = f"{name} pattern triggered. Confirmed {confirmed} of {detected} times."

    return summary
```

**Choosing the suggestion text (code, no LLM):**

```python
def get_suggestion(pattern, instance):
    """Get the appropriate suggestion based on intervention type and history."""

    intervention = pattern.get("intervention_type", "insight")

    # Primary suggestion
    if intervention == "warning":
        text = pattern.get("suggestion_text") or pattern.get("warning_text")
    elif intervention == "encouragement":
        text = pattern.get("encouragement_text")
    elif intervention == "suggestion":
        text = pattern.get("suggestion_text")
    else:
        text = pattern.get("insight_text")

    # Check for countermeasure from supporting evidence
    evidence = pattern.get("supporting_evidence", [])
    for entry in reversed(evidence):  # Most recent first
        desc = entry.get("description", "").lower()
        if "broken" in desc or "not confirmed" in desc:
            # This evidence shows when the pattern was broken — potential countermeasure
            return text, entry.get("description")

    return text, None
```

### Card API Response:

```json
{
    "cards": [
        {
            "instance_id": "late_dinner_poor_sleep_001_20260325",
            "pattern_name": "Late Dinner → Poor Sleep",
            "pattern_type": "simple_direct",
            "summary": "You had dinner at 10pm. This has affected your sleep 6 of 8 times.",
            "suggestion": "Try to finish dinner by 8:30pm.",
            "countermeasure": "The 2 times you avoided screens after eating late, you slept fine.",
            "tracking_status": "Monitoring tonight's sleep",
            "tracking_day": "Day 1 of 2",
            "confirmation_rate": 0.75,
            "confidence": "emerging",
            "is_positive": false
        }
    ]
}
```

### Tap → Active Card Detail View

When user taps an active pattern card:

```
GET /v2/patterns/active/{instance_id}
```

### Detail View Query:

```python
def get_active_pattern_detail(user_id, instance_id):
    """Fetch full detail for an active pattern instance."""

    # Get instance from UserActivePatterns
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    instance = None
    for inst in active_doc.get("active_patterns", []):
        if inst.get("instance_id") == instance_id:
            instance = inst
            break

    if not instance:
        return {"available": False}

    # Get parent pattern
    pattern = db["Pattern"].find_one(
        {"pattern_id": instance["pattern_id"]},
    )

    # Get last 3 supporting evidence entries (historical instances)
    evidence = pattern.get("supporting_evidence", [])[-3:]

    return {
        "instance": instance,
        "pattern": pattern,
        "recent_evidence": evidence,
    }
```

### Detail View Content:

**Section 1: Current Instance**

| Element | Source | Field Path |
|---|---|---|
| Trigger details | `ActivePatternInstance` | `daily_logs[0].notes` + `triggering_events` |
| Tracking timeline | `ActivePatternInstance` | `relevance_window.current_day` / `total_days` |
| Sequence steps (multi-day) | `ActivePatternInstance` | `sequence_progress.steps_completed` / `steps_total` |
| Expected outcome | `Pattern` | `simple_direct_data.expected_outcome` or `multi_day_sequence_data.sequence_steps` |
| Current outcome status | `ActivePatternInstance` | `outcome_status` |

**Section 2: Historical Context**

| Element | Source | Field Path |
|---|---|---|
| Last 2-3 instances | `Pattern` | `supporting_evidence[-3:]` — each has `date`, `description`, `event_ids` |
| Confirmation rate | `Pattern` | `statistics.times_confirmed` / `statistics.times_detected` |
| Suggestion | `Pattern` | `suggestion_text` |

**Detail API Response:**

```json
{
    "current_instance": {
        "instance_id": "late_dinner_poor_sleep_001_20260325",
        "triggered_at": "2026-03-25",
        "trigger_detail": "Dinner at 10pm — butter chicken and rice",
        "tracking_day": 1,
        "tracking_total_days": 2,
        "expected_outcome": "Sleep quality below baseline or duration under 6 hours",
        "outcome_status": "pending",
        "sequence_steps": null,
        "surfacing_history": [
            {
                "surfaced_at": "2026-03-25T09:00:00Z",
                "text": "You're eating late again. This usually affects your sleep.",
                "reaction": "acknowledged"
            }
        ]
    },

    "pattern": {
        "name": "Late Dinner → Poor Sleep",
        "type": "simple_direct",
        "confidence": "emerging",
        "confirmation_rate": 0.75,
        "times_confirmed": 6,
        "times_detected": 8,
        "suggestion": "Try to finish dinner by 8:30pm.",
        "typical_delay": "same_night"
    },

    "recent_history": [
        {
            "date": "2026-03-14",
            "description": "Dinner at 10pm → slept 5.5h. Confirmed.",
            "outcome": "confirmed"
        },
        {
            "date": "2026-03-08",
            "description": "Dinner at 9:30pm → slept 6h. Confirmed (milder).",
            "outcome": "confirmed"
        },
        {
            "date": "2026-02-22",
            "description": "Dinner at 10pm → slept 7.5h. Broken — took melatonin.",
            "outcome": "broken"
        }
    ]
}
```

**Collections queried: 2** (`UserActivePatterns` + `Pattern`). No computation. Direct reads.

---

## Resolved Pattern Card (Home Screen)

When a tracking instance's outcome is determined (next day), the card updates to show the result.

| Element | Source | Field Path |
|---|---|---|
| Outcome result | `ActivePatternInstance` | `outcome_status` — "occurred" / "not_occurred" |
| Result text | Composed | "Late dinner at 10pm → slept 5.5h. Confirmed (7 of 9)." |

The resolved card stays visible for the remainder of that day. After the nightly job runs, the instance is archived and removed from `UserActivePatterns`.

**No additional query needed** — the same active patterns query returns instances with updated `outcome_status`.

---

## Pattern Library (Navigation Tab)

### API Endpoint:

```
GET /v2/patterns/library?sort=recent
```

### Query:

```python
def get_pattern_library(user_id, sort="recent"):
    """Fetch all discovered patterns for the user's library."""

    # Fetch all non-invalidated patterns
    query = {
        "user_id": user_id,
        "invalidation.invalidated": {"$ne": True},
    }

    sort_field = [("statistics.last_detected", -1)]  # Default: most recently triggered
    if sort == "confidence":
        sort_field = [("confidence", -1), ("statistics.confirmation_rate", -1)]

    patterns = list(db["Pattern"].find(
        query,
        sort=sort_field,
    ))

    # Check which ones are currently active
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    active_pattern_ids = set()
    if active_doc:
        active_pattern_ids = {
            inst["pattern_id"]
            for inst in active_doc.get("active_patterns", [])
            if inst.get("status") == "tracking"
        }

    # Fetch invalidated patterns separately (hidden by default)
    invalidated = list(db["Pattern"].find(
        {
            "user_id": user_id,
            "invalidation.invalidated": True,
        },
        sort=[("invalidation.invalidated_at", -1)],
    ))

    return {
        "patterns": patterns,
        "active_pattern_ids": active_pattern_ids,
        "invalidated": invalidated,
    }
```

### Library List View — What to display per pattern:

| Element | Source | Field Path |
|---|---|---|
| Pattern name | `Pattern` | `pattern_name` |
| Confirmation rate | `Pattern` | `statistics.confirmation_rate` |
| Times detected | `Pattern` | `statistics.times_detected` |
| Times confirmed | `Pattern` | `statistics.times_confirmed` |
| Confidence | `Pattern` | `confidence` — observing / emerging / confirmed |
| Last triggered | `Pattern` | `statistics.last_detected` |
| Modules involved | `Pattern` | `modules_involved` — list of module names |
| Is positive | Derived | `intervention_type == "encouragement"` → positive, else negative |
| Currently active | Derived | `pattern_id in active_pattern_ids` |

### Library List API Response:

```json
{
    "patterns": [
        {
            "pattern_id": "late_dinner_poor_sleep_001",
            "pattern_name": "Late Dinner → Poor Sleep",
            "pattern_type": "simple_direct",
            "confidence": "emerging",
            "confirmation_rate": 0.75,
            "times_detected": 8,
            "times_confirmed": 6,
            "last_triggered": "2026-03-25",
            "modules": ["nutrition", "sleep"],
            "is_positive": false,
            "is_active": true
        },
        {
            "pattern_id": "morning_caffeine_performance_001",
            "pattern_name": "Morning Caffeine → Better Performance",
            "pattern_type": "simple_direct",
            "confidence": "confirmed",
            "confirmation_rate": 0.85,
            "times_detected": 12,
            "times_confirmed": 10,
            "last_triggered": "2026-03-20",
            "modules": ["caffeine", "training"],
            "is_positive": true,
            "is_active": false
        }
    ],

    "invalidated_count": 2,

    "sort_options": ["recent", "confidence", "frequency"]
}
```

**Collections queried: 2** (`Pattern` + `UserActivePatterns`). No computation. Direct reads.

### Tap → Library Pattern Detail

```
GET /v2/patterns/library/{pattern_id}
```

### Query:

```python
def get_pattern_detail(user_id, pattern_id):
    """Fetch complete detail for a pattern."""

    pattern = db["Pattern"].find_one({
        "user_id": user_id,
        "pattern_id": pattern_id,
    })

    if not pattern:
        return {"available": False}

    # Check if currently active
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    active_instance = None
    if active_doc:
        for inst in active_doc.get("active_patterns", []):
            if inst.get("pattern_id") == pattern_id and inst.get("status") == "tracking":
                active_instance = inst
                break

    return {
        "pattern": pattern,
        "active_instance": active_instance,
    }
```

### Pattern Detail View Content:

**Section 1: Pattern Identity**

| Element | Source | Field Path |
|---|---|---|
| Name | `Pattern` | `pattern_name` |
| Description | `Pattern` | `pattern_description` |
| Type | `Pattern` | `pattern_type` — simple_direct / multi_day_sequence / cyclical / long_term_trend |
| Modules | `Pattern` | `modules_involved` |
| Confidence | `Pattern` | `confidence` |

**Section 2: Statistics**

| Element | Source | Field Path |
|---|---|---|
| Confirmation rate | `Pattern` | `statistics.confirmation_rate` |
| Times detected | `Pattern` | `statistics.times_detected` |
| Times confirmed | `Pattern` | `statistics.times_confirmed` |
| Times broken | `Pattern` | `statistics.times_broken` |
| First discovered | `Pattern` | `discovered_at` |
| Last triggered | `Pattern` | `statistics.last_detected` |
| Last validated | `Pattern` | `last_validated` |

**Section 3: Confidence Journey**

Derived from `discovered_at`, `statistics`, and `confidence`:

```python
def build_confidence_journey(pattern):
    journey = []
    journey.append({
        "event": "Discovered",
        "date": pattern["discovered_at"],
    })

    confirmed = pattern.get("statistics", {}).get("times_confirmed", 0)
    if confirmed >= 3:
        journey.append({
            "event": "Became emerging (3rd confirmation)",
            "date": None,  # We don't track exact date — approximate from evidence
        })
    if confirmed >= 7 and pattern.get("confidence") == "confirmed":
        journey.append({
            "event": "Confirmed (7+ confirmations, >60% rate)",
            "date": None,
        })

    return journey
```

**Note:** We don't store the exact date confidence changed. We can approximate from `supporting_evidence` dates, or just show the milestones without dates. This is a minor gap — not worth adding a schema field for.

**Section 4: Evidence Timeline**

| Element | Source | Field Path |
|---|---|---|
| Evidence entries | `Pattern` | `supporting_evidence` — list of `{date, description, event_ids}` |

Each entry is a historical instance. Sorted by date descending. Shows the full track record.

```json
[
    {"date": "2026-03-14", "description": "Dinner at 10pm → slept 5.5h. Confirmed."},
    {"date": "2026-03-08", "description": "Dinner at 9:30pm → slept 6h. Confirmed."},
    {"date": "2026-02-22", "description": "Dinner at 10pm → slept 7.5h. Broken — took melatonin."},
    {"date": "2026-01-28", "description": "Dinner at 9pm → slept 7h. Broken."}
]
```

**Section 5: Guidance**

| Element | Source | Field Path |
|---|---|---|
| Warning text | `Pattern` | `warning_text` |
| Suggestion text | `Pattern` | `suggestion_text` |
| Encouragement text | `Pattern` | `encouragement_text` |
| Insight text | `Pattern` | `insight_text` |
| Intervention type | `Pattern` | `intervention_type` — determines which text is primary |
| Impact level | `Pattern` | `impact_level` |
| Actionability | `Pattern` | `actionability` |

**Section 6: Type-Specific Detail**

| Pattern Type | Source | Field Path |
|---|---|---|
| Simple direct: trigger + outcome | `Pattern` | `simple_direct_data.trigger_condition`, `.expected_outcome`, `.typical_delay`, `.strength` |
| Multi-day sequence: step chain | `Pattern` | `multi_day_sequence_data.sequence_steps[]` — each has `day`, `module`, `expected_event` |
| Cyclical: cycle info | `Pattern` | `cyclical_data.cycle_type`, `.phase_or_period`, `.recurrence_rate` |
| Long-term trend: metric + direction | `Pattern` | `long_term_trend_data.metric`, `.direction`, `.start_value`, `.current_value` |

**Section 7: User Interaction History**

| Element | Source | Field Path |
|---|---|---|
| Times surfaced | `Pattern` | `user_interaction.times_surfaced` |
| User reactions | `Pattern` | `user_interaction.user_reactions[]` — each has `reaction`, `date` |
| User found helpful | `Pattern` | `user_interaction.user_found_helpful` |
| Last surfaced | `Pattern` | `user_interaction.last_surfaced` |

### Pattern Detail API Response:

```json
{
    "pattern": {
        "pattern_id": "late_dinner_poor_sleep_001",
        "pattern_name": "Late Dinner → Poor Sleep",
        "pattern_type": "simple_direct",
        "description": "Eating dinner after 9pm tends to cause poor sleep quality",
        "modules": ["nutrition", "sleep"],
        "confidence": "emerging",

        "statistics": {
            "confirmation_rate": 0.75,
            "times_detected": 8,
            "times_confirmed": 6,
            "times_broken": 2,
            "first_detected": "2026-01-15",
            "last_detected": "2026-03-25",
            "last_validated": "2026-03-20"
        },

        "type_detail": {
            "trigger_module": "nutrition",
            "trigger_condition": "Dinner or large meal after 9:00 PM",
            "outcome_module": "sleep",
            "expected_outcome": "Sleep quality below baseline or duration under 6 hours",
            "typical_delay": "same_night",
            "strength": "moderate"
        },

        "guidance": {
            "primary_type": "warning",
            "warning_text": "Your late dinners appear to be affecting your sleep quality",
            "suggestion_text": "Try to finish dinner by 8:30pm",
            "impact_level": "high",
            "actionability": "highly_actionable"
        },

        "evidence_timeline": [
            {"date": "2026-03-14", "description": "Dinner at 10pm → slept 5.5h. Confirmed."},
            {"date": "2026-03-08", "description": "Dinner at 9:30pm → slept 6h. Confirmed."},
            {"date": "2026-02-22", "description": "Dinner at 10pm → slept 7.5h. Broken — took melatonin."},
            {"date": "2026-01-28", "description": "Dinner at 9pm → slept 7h. Broken."}
        ],

        "user_interaction": {
            "times_surfaced": 6,
            "last_surfaced": "2026-03-25",
            "user_found_helpful": true,
            "reactions": [
                {"reaction": "acknowledged", "date": "2026-03-25"},
                {"reaction": "followed_guidance", "date": "2026-03-08"}
            ]
        },

        "confidence_journey": [
            {"event": "Discovered", "date": "2026-01-15"},
            {"event": "Became emerging (3rd confirmation)", "date": null}
        ]
    },

    "currently_active": {
        "instance_id": "late_dinner_poor_sleep_001_20260325",
        "status": "tracking",
        "tracking_day": 1,
        "outcome_status": "pending"
    }
}
```

**Collections queried: 2** (`Pattern` + `UserActivePatterns`). No computation. Direct reads.

---

## Invalidated Patterns (Hidden Section)

Accessible via "Show invalidated patterns" toggle at bottom of library.

```
GET /v2/patterns/library?include_invalidated=true
```

These are patterns that were tracked but didn't hold up. Shown greyed out with:

| Element | Source | Field Path |
|---|---|---|
| Pattern name | `Pattern` | `pattern_name` |
| Invalidation reason | `Pattern` | `invalidation.invalidation_reason` |
| Invalidated at | `Pattern` | `invalidation.invalidated_at` |
| Confirmation rate (final) | `Pattern` | `statistics.confirmation_rate` |

---

## Visual Distinction: Positive vs Negative

| Type | How to determine | Visual |
|---|---|---|
| Negative | `intervention_type` is "warning" or "suggestion" | Warm/amber accent |
| Positive | `intervention_type` is "encouragement" | Green accent |
| Neutral/awareness | `intervention_type` is "insight" | Blue/grey accent |

Determined from `Pattern.intervention_type`. No computation — direct read.

---

## Collections Queried — Summary

| Screen | Collections | Queries | Computation |
|---|---|---|---|
| Home screen active cards | `UserActivePatterns` + `Pattern` | 1 + N (N = active count, usually 0-3) | Card text composition (code, no LLM) |
| Active card detail | `UserActivePatterns` + `Pattern` | 2 | None |
| Pattern library list | `Pattern` + `UserActivePatterns` | 2 | None |
| Pattern library detail | `Pattern` + `UserActivePatterns` | 2 | Confidence journey (simple code) |

**All queries indexed by `user_id`. No LLM calls at query time. No schema changes needed.**

---

## One Gap: Confidence Journey Dates

The exact dates when confidence progressed (observing → emerging → confirmed) are not stored. We store the current confidence level and the supporting evidence with dates, but not a log of "confidence changed on date X." This means the confidence journey section shows milestones without exact dates.

**Options:**
- Accept it — show "Discovered Jan 15. Became emerging after 3 confirmations. Confirmed after 7." without exact transition dates.
- Add a `confidence_history` array to Pattern schema — `[{level: "emerging", changed_at: date}, ...]`. Small schema addition.

**Recommendation:** Accept it for v1. Not worth a schema change. The evidence timeline already tells the story.

---

## Backend Changes Needed

**None for data.** Everything is stored in `Pattern` and `UserActivePatterns`.

**API endpoints needed:**
1. `GET /v2/patterns/active` — home screen active cards
2. `GET /v2/patterns/active/{instance_id}` — active card detail
3. `GET /v2/patterns/library` — library list (with sort + invalidated toggle)
4. `GET /v2/patterns/library/{pattern_id}` — library pattern detail

**No schema changes. No LLM calls. Pure read + simple code composition.**

---

## Summary of Decisions

| Decision | Choice |
|---|---|
| Active cards location | Home screen, swipable horizontal carousel |
| Card content | One-sentence summary + suggestion + tracking status |
| Card limit | No limit — all active patterns shown |
| Tap active card | Current instance detail + last 2-3 historical instances |
| Resolved cards | Stay visible for the day, show outcome |
| Library location | Own navigation tab |
| Library sorting | Recent (default), confidence, frequency |
| Library detail | Full evidence timeline + statistics + guidance + type detail + user interaction |
| Invalidated patterns | Hidden by default, toggle to show |
| Positive vs negative | Color accent based on intervention_type |
| Confidence journey dates | Not stored — accept approximation for v1 |
| Backend changes | 4 API endpoints only. No schema changes |
| Queries per request | 2-4 per screen. No LLM calls |
