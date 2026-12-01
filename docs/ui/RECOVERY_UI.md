# Recovery — Complete UI & API Specification

> **What this file is:** The complete specification for the recovery view — home screen card and detail screen. Every data field, every query, every section specified for direct API implementation.
>
> **Philosophy reference:** See `docs/RECOVERY_DESIGN.md` and `docs/recovery/` for the full recovery engine design.
>
> **Key advantage:** Recovery data is almost entirely in ONE document (`RecoveryAssessment`). One query returns everything the UI needs.

---

## Home Screen Recovery Card

### What to display:

| Element | Source Collection | Source Field | Notes |
|---|---|---|---|
| Bank score (0-100) | `RecoveryAssessment` | `bank.balance` | Number with color: green (70+), yellow (40-69), red (<40) |
| Bank state word | `RecoveryAssessment` | `bank.state` | full / moderate / low / depleted |
| Readiness sentence | `RecoveryAssessment` | `readiness.recommendation` | One-liner: "Upper body fresh — good day for pressing" |
| Lower body status | `RecoveryAssessment` | `accounts[0].status_label` | Word: fresh / recovering / fatigued |
| Upper body status | `RecoveryAssessment` | `accounts[1].status_label` | Same |
| Core status | `RecoveryAssessment` | `accounts[2].status_label` | Same |
| Cardiovascular status | `RecoveryAssessment` | `accounts[3].status_label` | Same |

### Query for the card:

```python
# ONE query — everything for the card is in this document
assessment = db["RecoveryAssessment"].find_one(
    {
        "user_id": user_id,
        "assessment_date": {"$gte": today_start, "$lte": today_end},
    },
    sort=[("assessment_date", -1)],
)

if assessment is None:
    # No assessment today — either sleep not logged or engine not active
    return {"available": False, "reason": "Log your sleep to see today's recovery"}

card = {
    "bank_score": assessment["bank"]["balance"],
    "bank_state": assessment["bank"]["state"],
    "readiness": assessment["readiness"]["recommendation"],
    "body_areas": [
        {
            "name": acc["account"],
            "status": acc["status_label"],
        }
        for acc in assessment["accounts"]
    ],
    "available": True,
}
```

**Total queries: 1.** Everything is in the RecoveryAssessment document.

---

## Full Recovery Detail Screen

### API Endpoint:

```
GET /v2/recovery?date=2026-03-25
```

Default: today. User can pass any date to view historical assessments.

### Query:

```python
def get_recovery_detail(user_id, date):
    """Fetch everything needed for the recovery detail screen."""

    day_start = date.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = date.replace(hour=23, minute=59, second=59, microsecond=999999)

    # PRIMARY: Today's assessment (contains almost everything)
    assessment = db["RecoveryAssessment"].find_one(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": day_start, "$lte": day_end},
        },
    )

    if assessment is None:
        return {"available": False}

    # SECONDARY: 7-day trend (for trend toggle)
    trend_cutoff = day_start - timedelta(days=7)
    trend_assessments = list(db["RecoveryAssessment"].find(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": trend_cutoff, "$lte": day_end},
        },
        {
            "assessment_date": 1,
            "bank.balance": 1,
            "accounts": 1,
        },
        sort=[("assessment_date", 1)],
    ))

    # TERTIARY: Active patterns (for pattern cards)
    # Only if assessment references patterns
    pattern_details = []
    if assessment.get("active_patterns_referenced"):
        for pattern_id in assessment["active_patterns_referenced"]:
            pattern = db["Pattern"].find_one(
                {"pattern_id": pattern_id},
                {
                    "pattern_name": 1,
                    "pattern_description": 1,
                    "confidence": 1,
                    "suggestion_text": 1,
                    "statistics.confirmation_rate": 1,
                },
            )
            if pattern:
                pattern_details.append(pattern)

    return {
        "assessment": assessment,
        "trend": trend_assessments,
        "patterns": pattern_details,
    }
```

**Total queries: 1 (assessment) + 1 (trend) + 0-N (patterns, usually 0-2) = 2-4 queries.**

---

## Detail Screen Sections — Field Mapping

### Section 1: Bank Score + Readiness

| Element | Field | Path in RecoveryAssessment |
|---|---|---|
| Bank score | `bank.balance` | `assessment["bank"]["balance"]` |
| Bank state | `bank.state` | `assessment["bank"]["state"]` |
| Bank detail | `bank.detail` | `assessment["bank"]["detail"]` |
| Readiness recommendation | `readiness.recommendation` | `assessment["readiness"]["recommendation"]` |
| Peak day status | `readiness.peak_day_status` | `assessment["readiness"]["peak_day_status"]` — null if no peak day set |
| Training phase | `phase` | `assessment["phase"]` |

**7-day bank trend data:**

```python
bank_trend = [
    {
        "date": doc["assessment_date"].strftime("%b %d"),
        "score": doc["bank"]["balance"],
    }
    for doc in trend_assessments
]
```

**Computation:** None. Direct read from stored documents.

### Section 2: Key Factors

| Element | Field | Path |
|---|---|---|
| Key factors list | `key_factors` | `assessment["key_factors"]` — list of 3-5 strings |

**Example output:**
```json
[
    "High-effort leg day yesterday with heavy squats, RDLs, leg press, and lunges",
    "Two of the last three nights were short and low-quality",
    "Energy reported low this morning",
    "Recent sessions have all been hard without a deload"
]
```

**Computation:** None. Direct read.

### Section 3: Body Area Breakdown

| Element | Field | Path |
|---|---|---|
| Account name | `accounts[].account` | "lower_body", "upper_body", "core", "cardiovascular" |
| Score (0-100) | `accounts[].balance` | Integer |
| Status label | `accounts[].status_label` | "well_recovered" / "moderately_recovered" / "partially_recovered" / "significantly_fatigued" / "depleted" |
| Detail text | `accounts[].detail` | Specific reason string |
| Trend | `accounts[].trend` | "rising" / "stable" / "declining" |
| Exercises involved | `accounts[].exercises_involved` | List of exercise names |
| Last trained | `accounts[].last_trained` | String like "24 hours ago" |
| Confidence | `accounts[].confidence` | "high" / "medium" / "low" |

**7-day per-account trend data:**

```python
def get_account_trend(trend_assessments, account_name):
    trend = []
    for doc in trend_assessments:
        for acc in doc.get("accounts", []):
            if acc["account"] == account_name:
                trend.append({
                    "date": doc["assessment_date"].strftime("%b %d"),
                    "score": acc["balance"],
                })
                break
    return trend
```

**Computation:** None for current data. Simple extraction from trend docs for the trend chart.

### Section 4: Input Summaries

| Element | Field | Path |
|---|---|---|
| Sleep summary | `sleep_summary` | `assessment["sleep_summary"]` |
| Training summary | `training_load_summary` | `assessment["training_load_summary"]` |
| Nutrition summary | `nutrition_summary` | `assessment["nutrition_summary"]` |
| Stress summary | `stress_summary` | `assessment["stress_summary"]` |
| Data completeness | `data_completeness` | `assessment["data_completeness"]` — float 0-1 |
| Estimated inputs | `estimated_inputs` | `assessment["estimated_inputs"]` — list of strings |

**Computation:** None. Direct read.

### Section 5: Warnings

| Element | Field | Path |
|---|---|---|
| Warnings list | `warnings` | `assessment["warnings"]` — list of strings |

Only displayed if list is non-empty. No placeholder needed.

**Computation:** None. Direct read.

### Section 6: Narrative

| Element | Field | Path |
|---|---|---|
| Full narrative | `narrative` | `assessment["narrative"]` — 150-250 word string |

**Computation:** None. Direct read.

### Section 7: Self-Report

| Element | Field | Path |
|---|---|---|
| User's self-report | `user_self_report` | `assessment["user_self_report"]` |
| Contradictions | `contradictions_noted` | `assessment["contradictions_noted"]` |

**Computation:** None. Direct read.

### Section 8: Active Patterns

| Element | Source | How |
|---|---|---|
| Pattern names | `Pattern` collection | Query by IDs from `assessment["active_patterns_referenced"]` |
| Pattern confidence | `Pattern.confidence` | Direct read from pattern doc |
| Pattern suggestion | `Pattern.suggestion_text` | Direct read |
| Confirmation rate | `Pattern.statistics.confirmation_rate` | Direct read |

**Only fetched if `active_patterns_referenced` is non-empty.** Usually 0-2 patterns.

### Section 9: Feedback

| Element | Field | Path |
|---|---|---|
| Current rating | `feedback_rating` | `assessment["feedback_rating"]` — nullable int 1-5 |
| Feedback timestamp | `feedback_at` | `assessment["feedback_at"]` |

**To submit feedback:**

```
POST /v2/recovery/feedback
Body: {"date": "2026-03-25", "rating": 4}
```

```python
def submit_feedback(user_id, date, rating):
    day_start = date.replace(hour=0, minute=0, second=0)
    day_end = date.replace(hour=23, minute=59, second=59)

    db["RecoveryAssessment"].update_one(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": day_start, "$lte": day_end},
        },
        {
            "$set": {
                "feedback_rating": rating,
                "feedback_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            },
        },
    )
```

---

## What Each Recovery Score Means — User-Facing Definitions

Accessible via an info button on the recovery screen.

**Overall Recovery (Bank):**
Your central nervous system and hormonal system — the "master battery" that powers everything. When this is low, nothing works well, even if individual muscles feel fine. It reflects: did you sleep enough, are you stressed, have you been pushing too hard overall? This is your body's overall capacity to handle training today.

*Bank tells you IF you should train hard today.*

**Lower Body:**
How recovered your legs are — quads, hamstrings, glutes, calves. Affected by squats, deadlifts, lunges, running, cycling. This tells you whether your legs can handle a hard session today or need more time to rebuild.

**Upper Body:**
How recovered your pressing and pulling muscles are — chest, back, shoulders, arms. Affected by bench press, rows, pull-ups, overhead press, swimming. This tells you whether your upper body is ready for a hard session today.

**Core:**
Your trunk — abs, lower back, obliques, stabilizers. These get worked indirectly by almost everything (squats, deadlifts, overhead pressing). They recover faster than limbs but can accumulate fatigue from daily heavy compound movements.

**Cardiovascular:**
Your heart, lungs, and aerobic system. Affected by running, cycling, swimming, and high-intensity conditioning work. This tells you whether you can sustain hard aerobic effort today or your engine needs more recovery from recent cardio load.

**How to read them together:**
Overall Recovery tells you IF you should train hard. The four body area scores tell you WHAT to train. Bank low but upper body fresh? A light upper body session works. Bank full and everything fresh? Go all out on whatever you want.

---

## Complete API Response Structure

```
GET /v2/recovery?date=2026-03-25
```

```json
{
    "available": true,
    "assessment_date": "2026-03-25",

    "bank": {
        "balance": 45,
        "state": "low",
        "detail": "Three hard sessions in a row, poor deposit quality across the last 3 nights"
    },

    "readiness": {
        "recommendation": "Prioritize upper-body session. Keep lower body to light technique work.",
        "peak_day_status": null
    },

    "phase": "maintenance",
    "confidence": "medium",

    "key_factors": [
        "High-effort leg day yesterday with heavy squats, RDLs, leg press, and lunges",
        "Two of the last three nights were short and low-quality",
        "Energy reported low this morning",
        "Recent sessions have all been hard without a deload"
    ],

    "accounts": [
        {
            "account": "lower_body",
            "balance": 34,
            "status_label": "significantly_fatigued",
            "detail": "Heavy squats 24h ago, typically need 48h. Soreness 4/10 reported.",
            "trend": "declining",
            "exercises_involved": ["squats", "Romanian deadlift", "leg press"],
            "last_trained": "24 hours ago",
            "confidence": "high"
        },
        {
            "account": "upper_body",
            "balance": 66,
            "status_label": "moderately_recovered",
            "detail": "Pull day 4 days ago. No direct upper body work since.",
            "trend": "rising",
            "exercises_involved": ["lat pulldowns", "face pulls"],
            "last_trained": "4 days ago",
            "confidence": "high"
        },
        {
            "account": "core",
            "balance": 50,
            "status_label": "partially_recovered",
            "detail": "Core taxed by heavy squats/RDLs yesterday and deadlifts 4 days ago.",
            "trend": "stable",
            "exercises_involved": [],
            "last_trained": "24 hours ago (indirect)",
            "confidence": "medium"
        },
        {
            "account": "cardiovascular",
            "balance": 68,
            "status_label": "moderately_recovered",
            "detail": "No dedicated cardio. Systemic bank drag reduces this slightly.",
            "trend": "stable",
            "exercises_involved": [],
            "last_trained": null,
            "confidence": "medium"
        }
    ],

    "input_summaries": {
        "sleep": "5.5h, quality 3/5, freshness N/A",
        "training": "3 strength sessions in the last 7 days; heavy legs yesterday",
        "nutrition": "Protein adequate, ~140g. Calories around maintenance.",
        "stress": "Elevated stress noted two nights ago"
    },

    "warnings": [
        "Active shoulder pain — avoid heavy overhead work",
        "5 consecutive hard days — consider a recovery day"
    ],

    "narrative": "Systemically you're carrying a clear fatigue signal today, driven by short sleep on two of the last three nights and a run of hard sessions...",

    "self_report": {
        "user_said": "I feel decent today, a bit tired but ready to go",
        "contradictions": "You reported feeling decent but sleep debt and low energy suggest limited readiness. We're prioritizing the data trend."
    },

    "active_patterns": [
        {
            "pattern_name": "Late Caffeine → Poor Sleep",
            "confidence": "confirmed",
            "confirmation_rate": 0.8,
            "suggestion": "Try to keep caffeine before 2pm"
        }
    ],

    "feedback": {
        "rating": null,
        "rated_at": null
    },

    "data_completeness": 0.85,
    "estimated_inputs": ["sleep_tuesday_estimated"],

    "trend_7day": {
        "bank": [
            {"date": "Mar 19", "score": 72},
            {"date": "Mar 20", "score": 68},
            {"date": "Mar 21", "score": 55},
            {"date": "Mar 22", "score": 50},
            {"date": "Mar 23", "score": 48},
            {"date": "Mar 24", "score": 42},
            {"date": "Mar 25", "score": 45}
        ],
        "lower_body": [
            {"date": "Mar 19", "score": 80},
            {"date": "Mar 20", "score": 75},
            {"date": "Mar 21", "score": 65},
            {"date": "Mar 22", "score": 60},
            {"date": "Mar 23", "score": 55},
            {"date": "Mar 24", "score": 40},
            {"date": "Mar 25", "score": 34}
        ]
    }
}
```

---

## Collections Queried Per Request

| Collection | Queries | Purpose |
|---|---|---|
| `RecoveryAssessment` | 1 | Today's assessment — contains 90% of the data |
| `RecoveryAssessment` | 1 | Last 7 days — for trend charts |
| `Pattern` | 0-2 | Only if patterns are referenced — fetch names and suggestions |

**Total: 2-4 queries. All indexed by `user_id` + date. Should complete in <50ms.**

The recovery detail screen is the simplest to implement because almost everything is in ONE pre-computed document. No query-time computation needed.

---

## Backend Changes Needed

**None.** Everything is stored in `RecoveryAssessment`. The only new code needed:

1. **API endpoint** (`GET /v2/recovery?date=...`) — fetches assessment + trend + patterns
2. **Feedback endpoint** (`POST /v2/recovery/feedback`) — stores star rating

No schema changes. No new collections. No LLM calls at query time. Pure read operations.

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home screen card | Bank score (0-100) + readiness sentence + body area status labels |
| Score format | Numbers shown (0-100) — builds trust via data |
| Body areas on card | Status labels only (fresh/recovering/fatigued), not numbers |
| Detail screen sections | 9 sections: bank+readiness, key factors, body areas, input summaries, warnings, narrative, self-report, patterns, feedback |
| Body area display | All 4 always shown — text explains which matter today |
| Date navigation | Query param — any historical day viewable |
| 7-day trend | Fetched from last 7 RecoveryAssessment docs |
| Contradictions | Shown honestly — user's report alongside data interpretation |
| Feedback | Star rating (1-5), separate POST endpoint |
| Backend changes needed | None — 2 API endpoints only |
| Queries per request | 2-4 total, <50ms expected |
