# Training Analytics — Complete UI & API Specification

> **What this file is:** The complete specification for the training analytics view — the bird's-eye view of training trends over weeks and months. Every data field, every query, every computation specified for direct API implementation.
>
> **How this differs from the Workout View:** The workout view shows ONE specific session ("how was today's push day?"). Training analytics shows trends OVER TIME ("how has my training been going over weeks/months?"). Different questions, different screens, same data source.

---

## Overview

Training analytics answers:
- "Is my bench actually going up?" → Progressive overload chart
- "Am I training balanced or skipping legs?" → Muscle group distribution
- "How consistent have I been?" → Training frequency heatmap
- "Am I doing enough work?" → Weekly volume trend
- "What are my all-time bests?" → PR board
- "Are my sessions getting better?" → Session quality trend

All data comes from `TrainingEvent` and `Conversation` collections. No LLM calls. All aggregation is code-based (sums, grouping, max comparisons).

---

## API Endpoint

```
GET /v2/training/analytics?period=4w
```

Period options: `4w` (default), `8w`, `12w`, `6m`

Returns all 6 sections in one response. Frontend renders them as scrollable sections.

---

## Handling Missing Data

**Core principle: Never fake data. Never hide gaps. Gaps ARE information.**

| Scenario | How it's handled |
|---|---|
| Week with zero training | Bar chart shows zero-height bar. Visible gap. |
| Day without training | Calendar heatmap shows grey. That's the point. |
| Exercise done only 3 times in 12 weeks | Line chart shows 3 data points connected. No fake interpolation. |
| Muscle group with zero volume | Spider chart axis shows zero. "You haven't trained legs." |
| Brand new user, zero data | API returns empty arrays. Frontend shows "Keep training and your analytics will build up here." |
| Exercise done only once | That one time IS the PR. Shown normally. |

---

## Section 1: Weekly Volume Trend

**What it shows:** Bar chart — total training volume per week over the selected period.

**User question it answers:** "Am I doing enough work? Is my volume trending up, down, or stable?"

### Query:

```python
def get_weekly_volume(user_id, period_days):
    """Aggregate total training volume per week."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    pipeline = [
        {"$match": {
            "user_id": user_id,
            "event_date": {"$gte": cutoff},
        }},
        {"$addFields": {
            "volume": {"$ifNull": ["$strength_data.total_volume_kg", 0]},
            "week": {"$dateToString": {
                "format": "%Y-W%V",
                "date": "$event_date",
            }},
        }},
        {"$group": {
            "_id": "$week",
            "total_volume": {"$sum": "$volume"},
            "session_count": {"$sum": 1},
            "avg_rpe": {"$avg": {"$ifNull": ["$rpe", 0]}},
        }},
        {"$sort": {"_id": 1}},
    ]

    results = list(db["TrainingEvent"].aggregate(pipeline))

    # Fill in missing weeks with zero
    weeks = _generate_week_labels(period_days)
    volume_by_week = {r["_id"]: r for r in results}

    filled = []
    for week_label in weeks:
        data = volume_by_week.get(week_label, {})
        filled.append({
            "week": week_label,
            "total_volume_kg": data.get("total_volume", 0),
            "session_count": data.get("session_count", 0),
            "avg_rpe": round(data.get("avg_rpe", 0), 1) if data.get("avg_rpe") else None,
        })

    # Calculate trend
    volumes = [w["total_volume_kg"] for w in filled]
    non_zero = [v for v in volumes if v > 0]
    trend = "stable"
    if len(non_zero) >= 3:
        first_half = sum(non_zero[:len(non_zero)//2]) / max(1, len(non_zero)//2)
        second_half = sum(non_zero[len(non_zero)//2:]) / max(1, len(non_zero) - len(non_zero)//2)
        if second_half > first_half * 1.1:
            trend = "increasing"
        elif second_half < first_half * 0.9:
            trend = "decreasing"

    return {
        "weeks": filled,
        "trend": trend,
        "period_total_volume": sum(volumes),
        "period_avg_weekly_volume": round(sum(volumes) / max(1, len(weeks))),
    }


def _generate_week_labels(period_days):
    """Generate ISO week labels for the period."""
    labels = []
    now = datetime.now(timezone.utc)
    for i in range(period_days // 7):
        date = now - timedelta(weeks=i)
        labels.append(date.strftime("%Y-W%V"))
    return sorted(set(labels))
```

### Response:

```json
{
    "weekly_volume": {
        "weeks": [
            {"week": "2026-W09", "total_volume_kg": 12500, "session_count": 4, "avg_rpe": 7.2},
            {"week": "2026-W10", "total_volume_kg": 13200, "session_count": 5, "avg_rpe": 7.5},
            {"week": "2026-W11", "total_volume_kg": 0, "session_count": 0, "avg_rpe": null},
            {"week": "2026-W12", "total_volume_kg": 14100, "session_count": 4, "avg_rpe": 7.8}
        ],
        "trend": "increasing",
        "period_total_volume": 39800,
        "period_avg_weekly_volume": 9950
    }
}
```

**Collections queried:** `TrainingEvent` — 1 aggregation pipeline.

---

## Section 2: Training Frequency (Calendar Heatmap)

**What it shows:** Calendar grid (like GitHub contributions) — each day colored by training activity.

**User question it answers:** "How consistent have I been? Where are my gaps?"

### Query:

```python
def get_training_frequency(user_id, period_days):
    """Get training activity per day for heatmap."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    pipeline = [
        {"$match": {
            "user_id": user_id,
            "event_date": {"$gte": cutoff},
        }},
        {"$addFields": {
            "day": {"$dateToString": {
                "format": "%Y-%m-%d",
                "date": "$event_date",
            }},
        }},
        {"$group": {
            "_id": "$day",
            "sessions": {"$sum": 1},
            "max_rpe": {"$max": {"$ifNull": ["$rpe", 5]}},
            "training_types": {"$addToSet": "$training_type"},
            "total_duration": {"$sum": {"$ifNull": ["$duration_minutes", 0]}},
        }},
        {"$sort": {"_id": 1}},
    ]

    results = list(db["TrainingEvent"].aggregate(pipeline))

    days = []
    for r in results:
        # Intensity level for heatmap color
        rpe = r.get("max_rpe", 5)
        if rpe >= 8:
            intensity = "high"
        elif rpe >= 6:
            intensity = "moderate"
        else:
            intensity = "light"

        days.append({
            "date": r["_id"],
            "sessions": r["sessions"],
            "intensity": intensity,
            "training_types": r["training_types"],
            "total_duration_minutes": r["total_duration"],
        })

    # Calculate consistency stats
    total_days_in_period = period_days
    training_days = len(days)
    consistency_pct = round(training_days / total_days_in_period * 100) if total_days_in_period > 0 else 0

    # Current streak
    streak = _calculate_current_streak(results)

    return {
        "days": days,
        "training_days_count": training_days,
        "total_days_in_period": total_days_in_period,
        "consistency_percentage": consistency_pct,
        "current_streak": streak,
        "avg_sessions_per_week": round(training_days / max(1, period_days / 7), 1),
    }


def _calculate_current_streak(day_results):
    """Count consecutive training days ending today/yesterday."""
    if not day_results:
        return 0

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")

    training_dates = sorted([r["_id"] for r in day_results], reverse=True)

    # Must start from today or yesterday
    if training_dates[0] != today and training_dates[0] != yesterday:
        return 0

    streak = 1
    for i in range(1, len(training_dates)):
        prev_date = datetime.strptime(training_dates[i-1], "%Y-%m-%d")
        curr_date = datetime.strptime(training_dates[i], "%Y-%m-%d")
        if (prev_date - curr_date).days == 1:
            streak += 1
        else:
            break

    return streak
```

### Response:

```json
{
    "training_frequency": {
        "days": [
            {"date": "2026-03-03", "sessions": 1, "intensity": "high", "training_types": ["strength"], "total_duration_minutes": 60},
            {"date": "2026-03-05", "sessions": 1, "intensity": "moderate", "training_types": ["strength"], "total_duration_minutes": 55},
            {"date": "2026-03-07", "sessions": 1, "intensity": "high", "training_types": ["strength"], "total_duration_minutes": 65}
        ],
        "training_days_count": 16,
        "total_days_in_period": 28,
        "consistency_percentage": 57,
        "current_streak": 3,
        "avg_sessions_per_week": 4.0
    }
}
```

**Collections queried:** `TrainingEvent` — 1 aggregation pipeline.

---

## Section 3: Progressive Overload per Exercise

**What it shows:** Line chart showing weight or volume progression for a specific exercise over time.

**User question it answers:** "Is my bench press actually going up?"

### API:

```
GET /v2/training/analytics/exercise/{exercise_name}?period=12w
```

User selects the exercise from a dropdown. The dropdown is populated from all unique exercise names in their history.

### Query:

```python
def get_exercise_progression(user_id, exercise_name, period_days):
    """Get per-session data for a specific exercise."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    # Find all TrainingEvents containing this exercise
    events = list(db["TrainingEvent"].find(
        {
            "user_id": user_id,
            "event_date": {"$gte": cutoff},
            "strength_data.exercises.exercise_name": {
                "$regex": exercise_name, "$options": "i",
            },
        },
        sort=[("event_date", 1)],
    ))

    data_points = []
    for event in events:
        date = event["event_date"].strftime("%Y-%m-%d")

        # Find the matching exercise in this event
        for ex in event.get("strength_data", {}).get("exercises", []):
            if exercise_name.lower() in ex.get("exercise_name", "").lower():
                sets = ex.get("sets", [])
                if not sets:
                    continue

                # Best set (highest weight)
                best_weight = max((s.get("weight_kg", 0) or 0) for s in sets)
                best_reps_at_best_weight = 0
                for s in sets:
                    if (s.get("weight_kg", 0) or 0) == best_weight:
                        best_reps_at_best_weight = max(
                            best_reps_at_best_weight,
                            s.get("reps", 0) or 0,
                        )

                # Total exercise volume
                exercise_volume = sum(
                    (s.get("weight_kg", 0) or 0) * (s.get("reps", 0) or 0)
                    for s in sets
                )

                # Estimated 1RM (Epley formula)
                e1rm = None
                if best_weight > 0 and best_reps_at_best_weight > 0 and best_reps_at_best_weight <= 10:
                    e1rm = round(best_weight * (1 + best_reps_at_best_weight / 30), 1)

                data_points.append({
                    "date": date,
                    "best_weight_kg": best_weight,
                    "best_reps_at_weight": best_reps_at_best_weight,
                    "total_sets": len(sets),
                    "total_volume_kg": exercise_volume,
                    "estimated_1rm": e1rm,
                    "rpe": event.get("rpe"),
                })
                break

    # Calculate progression
    progression = "insufficient_data"
    if len(data_points) >= 3:
        first_weight = data_points[0]["best_weight_kg"]
        last_weight = data_points[-1]["best_weight_kg"]
        if last_weight > first_weight:
            progression = "increasing"
        elif last_weight < first_weight:
            progression = "decreasing"
        else:
            progression = "stable"

    return {
        "exercise_name": exercise_name,
        "data_points": data_points,
        "progression": progression,
        "total_sessions": len(data_points),
    }


def get_exercise_list(user_id):
    """Get all unique exercise names for the dropdown."""

    pipeline = [
        {"$match": {"user_id": user_id}},
        {"$unwind": "$strength_data.exercises"},
        {"$group": {
            "_id": "$strength_data.exercises.exercise_name",
            "count": {"$sum": 1},
            "last_done": {"$max": "$event_date"},
        }},
        {"$sort": {"count": -1}},
    ]

    results = list(db["TrainingEvent"].aggregate(pipeline))

    return [
        {
            "exercise_name": r["_id"],
            "times_performed": r["count"],
            "last_done": r["last_done"].strftime("%Y-%m-%d"),
        }
        for r in results if r["_id"]
    ]
```

### Response:

```json
{
    "exercise_progression": {
        "exercise_name": "Bench Press",
        "progression": "increasing",
        "total_sessions": 8,
        "data_points": [
            {"date": "2026-01-15", "best_weight_kg": 40, "best_reps_at_weight": 8, "total_sets": 4, "total_volume_kg": 1280, "estimated_1rm": 50.7, "rpe": 7},
            {"date": "2026-01-22", "best_weight_kg": 42.5, "best_reps_at_weight": 8, "total_sets": 4, "total_volume_kg": 1360, "estimated_1rm": 53.8, "rpe": 7},
            {"date": "2026-02-05", "best_weight_kg": 45, "best_reps_at_weight": 8, "total_sets": 4, "total_volume_kg": 1440, "estimated_1rm": 57.0, "rpe": 8},
            {"date": "2026-03-25", "best_weight_kg": 50, "best_reps_at_weight": 8, "total_sets": 4, "total_volume_kg": 1560, "estimated_1rm": 63.3, "rpe": 7}
        ]
    }
}
```

**Note on X-axis:** Chart shows data points only on dates with actual sessions. No fake interpolation between dates. If the user did bench on Jan 15 and then Feb 5 (3-week gap), the line connects those two points directly.

**Collections queried:** `TrainingEvent` — 1 query for data, 1 aggregation for exercise list.

---

## Section 4: Muscle Group Balance (Spider Chart)

**What it shows:** Radar chart with 6 axes showing volume distribution across muscle groups over the selected period. Optionally compared to previous period.

**User question it answers:** "Am I training balanced? Am I neglecting anything?"

### Query:

```python
def get_muscle_group_balance(user_id, period_days):
    """Compute muscle group volume distribution over a period."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)
    prev_cutoff = cutoff - timedelta(days=period_days)

    # Current period
    current_events = list(db["TrainingEvent"].find(
        {"user_id": user_id, "event_date": {"$gte": cutoff}},
    ))

    # Previous period (for comparison)
    previous_events = list(db["TrainingEvent"].find(
        {"user_id": user_id, "event_date": {"$gte": prev_cutoff, "$lt": cutoff}},
    ))

    current_dist = _compute_distribution(current_events)
    previous_dist = _compute_distribution(previous_events) if previous_events else None

    # Identify imbalances
    imbalances = []
    if current_dist:
        max_val = max(current_dist.values())
        for group, val in current_dist.items():
            if max_val > 0 and val < max_val * 0.2:
                imbalances.append(f"{group} is undertrained ({val}% of max)")

    return {
        "current_period": current_dist,
        "previous_period": previous_dist,
        "imbalances": imbalances,
        "period_label": f"Last {period_days // 7} weeks",
    }


def _compute_distribution(events):
    """Compute muscle group volume from a list of TrainingEvents."""
    from calorify.docs.ui  # Reference only — actual map below

    EXERCISE_MUSCLE_MAP = {
        "bench press": {"chest": 0.5, "shoulders": 0.3, "arms": 0.2},
        "incline bench": {"chest": 0.5, "shoulders": 0.3, "arms": 0.2},
        "incline dumbbell press": {"chest": 0.5, "shoulders": 0.3, "arms": 0.2},
        "overhead press": {"shoulders": 0.5, "arms": 0.3, "chest": 0.2},
        "shoulder press": {"shoulders": 0.5, "arms": 0.3, "chest": 0.2},
        "lateral raises": {"shoulders": 0.9, "arms": 0.1},
        "tricep pushdowns": {"arms": 0.9, "chest": 0.1},
        "bicep curls": {"arms": 1.0},
        "pull-ups": {"back": 0.6, "arms": 0.3, "core": 0.1},
        "lat pulldowns": {"back": 0.6, "arms": 0.3, "core": 0.1},
        "barbell rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
        "deadlift": {"back": 0.3, "legs": 0.4, "core": 0.3},
        "romanian deadlift": {"legs": 0.5, "back": 0.3, "core": 0.2},
        "squats": {"legs": 0.6, "core": 0.2, "back": 0.2},
        "leg press": {"legs": 0.9, "core": 0.1},
        "lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
        "face pulls": {"back": 0.4, "shoulders": 0.4, "arms": 0.2},
        "dips": {"chest": 0.4, "arms": 0.4, "shoulders": 0.2},
        "push-ups": {"chest": 0.4, "arms": 0.3, "shoulders": 0.2, "core": 0.1},
    }

    raw = {}
    for event in events:
        for ex in event.get("strength_data", {}).get("exercises", []):
            name = ex.get("exercise_name", "").lower()
            sets = ex.get("sets", [])

            volume = sum(
                (s.get("weight_kg", 0) or 0) * (s.get("reps", 0) or 0)
                for s in sets
            )
            if volume == 0:
                volume = sum((s.get("reps", 0) or 0) * 10 for s in sets)

            # Find muscle mapping
            muscles = None
            for key, mapping in EXERCISE_MUSCLE_MAP.items():
                if key in name or name in key:
                    muscles = mapping
                    break

            if muscles is None:
                # Keyword fallback
                if any(w in name for w in ["press", "push", "bench", "fly"]):
                    muscles = {"chest": 0.4, "shoulders": 0.3, "arms": 0.3}
                elif any(w in name for w in ["row", "pull", "lat", "back"]):
                    muscles = {"back": 0.5, "arms": 0.3, "core": 0.2}
                elif any(w in name for w in ["squat", "lunge", "leg", "calf"]):
                    muscles = {"legs": 0.7, "core": 0.2, "back": 0.1}
                elif any(w in name for w in ["curl", "extension", "tricep", "bicep"]):
                    muscles = {"arms": 0.9, "shoulders": 0.1}
                else:
                    muscles = {"chest": 0.17, "back": 0.17, "shoulders": 0.17, "arms": 0.17, "core": 0.16, "legs": 0.16}

            for muscle, proportion in muscles.items():
                raw[muscle] = raw.get(muscle, 0) + (volume * proportion)

    # Normalize to 0-100
    max_val = max(raw.values()) if raw else 1
    if max_val > 0:
        return {k: round(v / max_val * 100) for k, v in raw.items()}
    return {k: 0 for k in ["chest", "back", "shoulders", "arms", "core", "legs"]}
```

### Response:

```json
{
    "muscle_group_balance": {
        "current_period": {
            "chest": 85,
            "back": 75,
            "shoulders": 60,
            "arms": 50,
            "core": 30,
            "legs": 100
        },
        "previous_period": {
            "chest": 80,
            "back": 70,
            "shoulders": 55,
            "arms": 45,
            "core": 25,
            "legs": 90
        },
        "imbalances": ["core is undertrained (30% of max)"],
        "period_label": "Last 4 weeks"
    }
}
```

**Note:** The exercise-to-muscle mapping is the SAME hardcoded table used in the workout view. Shared utility — defined once, used in both places. No LLM needed.

**Collections queried:** `TrainingEvent` — 2 queries (current period + previous period).

---

## Section 5: PR Board

**What it shows:** List of exercises with all-time personal records.

**User question it answers:** "What are my bests? When did I hit them?"

### Query:

```python
def get_pr_board(user_id):
    """Get all-time PRs for each exercise."""

    # Get all training events
    events = list(db["TrainingEvent"].find(
        {"user_id": user_id},
        {
            "event_date": 1,
            "strength_data.exercises": 1,
        },
    ))

    prs = {}  # exercise_name → {weight, reps, volume, date, e1rm}

    for event in events:
        date = event["event_date"]
        for ex in event.get("strength_data", {}).get("exercises", []):
            name = ex.get("exercise_name", "")
            if not name:
                continue

            name_lower = name.lower()
            for s in ex.get("sets", []):
                weight = s.get("weight_kg", 0) or 0
                reps = s.get("reps", 0) or 0
                volume = weight * reps

                if name_lower not in prs or volume > prs[name_lower]["volume"]:
                    e1rm = None
                    if weight > 0 and 0 < reps <= 10:
                        e1rm = round(weight * (1 + reps / 30), 1)

                    prs[name_lower] = {
                        "exercise_name": name,
                        "weight_kg": weight,
                        "reps": reps,
                        "volume": volume,
                        "estimated_1rm": e1rm,
                        "date": date.strftime("%Y-%m-%d"),
                        "days_ago": (datetime.now(timezone.utc) - date).days,
                    }

    # Sort by most recent PR first
    pr_list = sorted(prs.values(), key=lambda x: x["date"], reverse=True)

    return {"prs": pr_list, "total_exercises_tracked": len(pr_list)}
```

### Response:

```json
{
    "pr_board": {
        "total_exercises_tracked": 12,
        "prs": [
            {
                "exercise_name": "Bench Press",
                "weight_kg": 50,
                "reps": 8,
                "volume": 400,
                "estimated_1rm": 63.3,
                "date": "2026-03-25",
                "days_ago": 0
            },
            {
                "exercise_name": "Squats",
                "weight_kg": 60,
                "reps": 8,
                "volume": 480,
                "estimated_1rm": 76.0,
                "date": "2026-03-20",
                "days_ago": 5
            },
            {
                "exercise_name": "Deadlift",
                "weight_kg": 72.5,
                "reps": 5,
                "volume": 362.5,
                "estimated_1rm": 84.6,
                "date": "2026-03-18",
                "days_ago": 7
            }
        ]
    }
}
```

**Performance note:** This scans ALL TrainingEvents for the user. For users with 6+ months of daily training, this could be slow. **Optimization for later:** maintain a `pr_records` dict in TrainingMemory, updated by the nightly job. For v1, the scan is acceptable.

**Collections queried:** `TrainingEvent` — 1 query (all events).

---

## Section 6: Session Quality Trend

**What it shows:** Dot chart showing session quality (strong/normal/below_normal/intentional_light) over time.

**User question it answers:** "Are my sessions getting better or worse overall?"

### Query:

```python
def get_session_quality_trend(user_id, period_days):
    """Get performance summary quality for each workout session."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    conversations = list(db["Conversation"].find(
        {
            "user_id": user_id,
            "mode": "workout",
            "started_at": {"$gte": cutoff},
            "performance_summary": {"$exists": True, "$ne": None},
        },
        {
            "started_at": 1,
            "performance_summary.session_quality": 1,
            "performance_summary.key_observation": 1,
            "duration_minutes": 1,
        },
        sort=[("started_at", 1)],
    ))

    # Map quality to numeric for trend calculation
    quality_map = {"strong": 3, "normal": 2, "below_normal": 1, "intentional_light": 0, "insufficient_data": None}

    data_points = []
    for conv in conversations:
        perf = conv.get("performance_summary", {})
        quality = perf.get("session_quality", "insufficient_data")

        data_points.append({
            "date": conv["started_at"].strftime("%Y-%m-%d"),
            "session_quality": quality,
            "quality_numeric": quality_map.get(quality),
            "key_observation": perf.get("key_observation"),
        })

    # Calculate trend
    numeric_values = [d["quality_numeric"] for d in data_points if d["quality_numeric"] is not None]
    trend = "insufficient_data"
    if len(numeric_values) >= 4:
        first_half = sum(numeric_values[:len(numeric_values)//2]) / max(1, len(numeric_values)//2)
        second_half = sum(numeric_values[len(numeric_values)//2:]) / max(1, len(numeric_values) - len(numeric_values)//2)
        if second_half > first_half + 0.3:
            trend = "improving"
        elif second_half < first_half - 0.3:
            trend = "declining"
        else:
            trend = "stable"

    # Count by quality
    quality_counts = {}
    for d in data_points:
        q = d["session_quality"]
        quality_counts[q] = quality_counts.get(q, 0) + 1

    return {
        "data_points": data_points,
        "trend": trend,
        "quality_counts": quality_counts,
        "total_sessions": len(data_points),
    }
```

### Response:

```json
{
    "session_quality_trend": {
        "trend": "improving",
        "total_sessions": 16,
        "quality_counts": {
            "strong": 6,
            "normal": 8,
            "below_normal": 1,
            "intentional_light": 1
        },
        "data_points": [
            {"date": "2026-03-01", "session_quality": "normal", "key_observation": "Standard push day, nothing unusual."},
            {"date": "2026-03-03", "session_quality": "normal", "key_observation": "Volume in line with recent average."},
            {"date": "2026-03-05", "session_quality": "strong", "key_observation": "New squat PR — 60kg x 8."},
            {"date": "2026-03-25", "session_quality": "strong", "key_observation": "Nearly matched bench PR while increasing volume."}
        ]
    }
}
```

**Note:** This only works for sessions that have `performance_summary` — which is generated post-workout. Quick-call conversations that happen to mention training won't have this. That's correct — session quality is only meaningful for dedicated workout sessions.

**Collections queried:** `Conversation` — 1 query.

---

## Exercise Dropdown (Shared Component)

Used by Section 3 (progressive overload). Lists all exercises the user has ever done, sorted by frequency.

```
GET /v2/training/analytics/exercises
```

Response:

```json
{
    "exercises": [
        {"exercise_name": "Bench Press", "times_performed": 24, "last_done": "2026-03-25"},
        {"exercise_name": "Squats", "times_performed": 20, "last_done": "2026-03-20"},
        {"exercise_name": "Deadlift", "times_performed": 18, "last_done": "2026-03-18"},
        {"exercise_name": "Overhead Press", "times_performed": 16, "last_done": "2026-03-25"},
        {"exercise_name": "Barbell Rows", "times_performed": 14, "last_done": "2026-03-18"}
    ]
}
```

**Collections queried:** `TrainingEvent` — 1 aggregation.

---

## Complete API Response Structure

```
GET /v2/training/analytics?period=4w
```

```json
{
    "period": "4w",
    "period_days": 28,

    "weekly_volume": { ... },
    "training_frequency": { ... },
    "muscle_group_balance": { ... },
    "pr_board": { ... },
    "session_quality_trend": { ... },

    "exercise_list": [ ... ]
}
```

The progressive overload chart is a separate endpoint because it requires an exercise name parameter:

```
GET /v2/training/analytics/exercise/Bench%20Press?period=12w
```

---

## Collections Queried — Summary

| Section | Collection | Queries | Computation |
|---|---|---|---|
| Weekly volume | `TrainingEvent` | 1 aggregation | Week grouping, trend calculation |
| Training frequency | `TrainingEvent` | 1 aggregation | Day grouping, streak calculation |
| Progressive overload | `TrainingEvent` | 1 query | Best set extraction, e1RM formula |
| Muscle group balance | `TrainingEvent` | 2 queries (current + previous) | Exercise→muscle mapping (hardcoded), normalization |
| PR board | `TrainingEvent` | 1 query (all events) | Max weight×reps per exercise |
| Session quality | `Conversation` | 1 query | Quality trend calculation |
| Exercise list | `TrainingEvent` | 1 aggregation | Distinct exercise names |

**Total for main endpoint: 6-7 queries + aggregations. All on `TrainingEvent` collection indexed by `user_id` + `event_date`. Should complete in <200ms.**

**Progressive overload is separate: 1 query.**

---

## Backend Changes Needed

**None for data.** Everything is stored in `TrainingEvent` and `Conversation`.

**API endpoints needed:**
1. `GET /v2/training/analytics?period=4w` — main analytics (5 sections + exercise list)
2. `GET /v2/training/analytics/exercise/{name}?period=12w` — per-exercise progression
3. `GET /v2/training/analytics/exercises` — exercise dropdown list

**Utility needed:**
- Exercise-to-muscle mapping lookup table — shared with workout view. Define ONCE in a utility module, import in both places.
- Estimated 1RM formula (Epley) — simple function: `weight * (1 + reps/30)`

**No schema changes. No LLM calls. All code-based aggregation and computation.**

---

## Summary of Decisions

| Decision | Choice |
|---|---|
| Location | Training tab or section in the app |
| Period selector | 4w (default) / 8w / 12w / 6m |
| Sections | 6: weekly volume, frequency heatmap, progressive overload, muscle balance, PR board, session quality |
| Progressive overload | Separate endpoint with exercise selector |
| Muscle group chart | Spider/radar, 6 axes, hardcoded mapping, compared to previous period |
| PR detection | All-time best per exercise, sorted by recency |
| Session quality | From performance_summary.session_quality on Conversation |
| Missing data | Zero bars, grey days, connected dots. Never fake. Gaps are information. |
| Empty state | "Keep training and your analytics will build up here" |
| Backend changes | 3 API endpoints + shared exercise→muscle utility. No schema changes. |
| Estimated query time | <200ms for main endpoint |
