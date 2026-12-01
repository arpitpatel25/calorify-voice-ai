# Workout View — Complete UI & API Specification

> **What this file is:** The complete specification for what the workout view shows, where every piece of data comes from, which collections to query, and how to compute anything that isn't directly stored. Written so that implementing the API endpoints is straightforward — every field, every query, every computation is specified.
>
> **Core principle:** Not just a log of sets and reps. An enriched, insightful view that connects training to recovery, sleep, nutrition, and patterns. Every time the user opens it, there's something new to learn about their session.

---

## The "Workout is Ready" Flow

1. User completes a workout conversation (voice)
2. Post-conversation pipeline runs:
   - Flow 1: Extracts TrainingEvent with structured exercise data
   - Flow 4: Updates memory
   - Performance Summary: LLM generates contextual summary
   - Onboarding extraction (if needed)
   - Recovery trigger (if sleep was logged)
3. Notification sent: "Your workout is ready"
4. User taps → sees the workout view

---

## Home Screen Workout Card

### What to display:

| Element | Source Collection | Source Field | Query |
|---|---|---|---|
| Session name | `Conversation` | `workout_state.blocks[0].name` OR `training_type_hint` | Fetch Conversation by `user_id + mode=workout + today's date` |
| Duration | `Conversation` | `duration_minutes` | Same doc |
| Total volume | `TrainingEvent` | `strength_data.total_volume_kg` | Fetch TrainingEvent by `conversation_id` |
| Total distance (cardio) | `TrainingEvent` | `cardio_data.total_distance_km` | Same query |
| Exercise count | `Conversation` | `workout_state.total_exercises` OR count `blocks[].exercises[]` | Same Conversation doc |
| Set count | `Conversation` | `workout_state.total_entries` | Same doc |
| Performance quality | `Conversation` | `performance_summary.session_quality` | Same doc |
| PR count | Computed | Compare today's exercises against historical TrainingEvents | See PR Detection below |

### If multiple workouts today:

Query: `db.Conversation.find({user_id, mode: "workout", started_at: {$gte: today_start, $lte: today_end}})` sorted by `started_at`.

If 1 result → card shows that workout directly.
If 2+ results → card shows "2 workouts today · X min total" → tap shows list → tap individual workout opens detail.

### Query for the card:

```python
# One query to get today's workout conversations
conversations = db["Conversation"].find(
    {
        "user_id": user_id,
        "mode": "workout",
        "started_at": {"$gte": today_start, "$lte": today_end},
    },
    sort=[("started_at", -1)],
)

# For each conversation, the card data is all in the Conversation doc:
# - duration_minutes
# - workout_state.total_exercises, total_entries
# - performance_summary.session_quality
# - workout_state.blocks[0].name (session name)

# For total volume, fetch the TrainingEvent:
training_event = db["TrainingEvent"].find_one(
    {"conversation_id": str(conversation_id)},
    {"strength_data.total_volume_kg": 1, "cardio_data.total_distance_km": 1},
)
```

---

## Full Workout Detail View

### API Endpoint Design

One endpoint that returns everything the detail screen needs:

```
GET /v2/workouts/{conversation_id}
```

Returns a single JSON response containing all 7 sections pre-assembled. The backend does the queries and computation, the frontend just renders.

---

### Section 1: Performance Summary

**What to display:**
- Key observation (bold, prominent): one sentence highlight
- Full summary: 3-5 sentences
- Volume vs baseline: comparison text
- Session quality: strong / normal / below_normal / intentional_light
- Limiting factors: list of factors that affected performance
- Was intentional light: boolean

**Data source:** Single field on the Conversation document.

```python
# Query
conversation = db["Conversation"].find_one({"_id": ObjectId(conversation_id)})

# Extract
perf = conversation.get("performance_summary", {})

response = {
    "key_observation": perf.get("key_observation"),
    "summary": perf.get("summary"),
    "volume_vs_baseline": perf.get("volume_vs_baseline"),
    "session_quality": perf.get("session_quality"),
    "limiting_factors": perf.get("limiting_factors", []),
    "was_intentional_light": perf.get("was_intentional_light", False),
}
```

**Computation:** None. Direct read.

---

### Section 2: Exercise-by-Exercise Breakdown

**What to display per exercise:**

| Element | Source | How |
|---|---|---|
| Exercise name | `Conversation.workout_state.blocks[].exercises[].name` | Direct read |
| Set-by-set data | `Conversation.workout_state.blocks[].exercises[].entries[]` | Direct read. Each entry has: `reps`, `weight`, `duration_seconds`, `rpe`, `timestamp` |
| Exercise status | `Conversation.workout_state.blocks[].exercises[].status` | Direct read: completed / skipped |
| Exercise notes | `Conversation.workout_state.blocks[].exercises[].notes` | Direct read |
| Comparison to last time | `TrainingEvent` collection | Query (see below) |
| PR detection | `TrainingEvent` collection | Query + comparison (see below) |
| "NEW" badge | `TrainingEvent` collection | Query — if zero historical results for this exercise name |

**Query for current session exercises:**

```python
conversation = db["Conversation"].find_one({"_id": ObjectId(conversation_id)})
workout_state = conversation.get("workout_state", {})

exercises = []
for block in workout_state.get("blocks", []):
    for exercise in block.get("exercises", []):
        exercises.append({
            "name": exercise["name"],
            "status": exercise.get("status", "completed"),
            "entries": exercise.get("entries", []),
            "notes": exercise.get("notes"),
            "started_at": exercise.get("started_at"),
        })
```

**Per-exercise historical comparison:**

For each exercise, query the last 2-3 times the user did this exercise:

```python
def get_exercise_history(user_id, exercise_name, exclude_conversation_id, limit=3):
    """Find last N occurrences of an exercise in TrainingEvent."""

    # Query all TrainingEvents with this exercise name
    pipeline = [
        {"$match": {
            "user_id": user_id,
            "conversation_id": {"$ne": exclude_conversation_id},
            "strength_data.exercises.exercise_name": {
                "$regex": exercise_name, "$options": "i"
            },
        }},
        {"$sort": {"event_date": -1}},
        {"$limit": limit},
        {"$project": {
            "event_date": 1,
            "strength_data.exercises": {
                "$filter": {
                    "input": "$strength_data.exercises",
                    "cond": {"$regexMatch": {
                        "input": "$$this.exercise_name",
                        "regex": exercise_name,
                        "options": "i",
                    }},
                },
            },
        }},
    ]

    return list(db["TrainingEvent"].aggregate(pipeline))
```

The comparison output:

```python
{
    "exercise_name": "Bench Press",
    "today": {"sets": 4, "best_set": "8 × 50kg", "total_volume": 1560},
    "history": [
        {
            "date": "2026-03-18",
            "sets": 4,
            "best_set": "8 × 47.5kg",
            "total_volume": 1480,
            "change": "+2.5kg on best set, +80kg volume"
        },
        {
            "date": "2026-03-11",
            "sets": 4,
            "best_set": "8 × 45kg",
            "total_volume": 1400,
            "change": "+5kg on best set over 2 weeks"
        },
    ],
    "is_new_exercise": False,
}
```

**PR Detection:**

```python
def detect_pr(user_id, exercise_name, today_best_weight, today_best_reps):
    """Check if today's best set is a PR for this exercise."""

    # Find the historical best for this exercise
    all_events = db["TrainingEvent"].find(
        {
            "user_id": user_id,
            "strength_data.exercises.exercise_name": {
                "$regex": exercise_name, "$options": "i"
            },
        },
        {"strength_data.exercises": 1},
    )

    historical_best_volume = 0  # weight × reps
    historical_best_weight = 0

    for event in all_events:
        for ex in event.get("strength_data", {}).get("exercises", []):
            if exercise_name.lower() in ex.get("exercise_name", "").lower():
                for s in ex.get("sets", []):
                    weight = s.get("weight_kg", 0) or 0
                    reps = s.get("reps", 0) or 0
                    vol = weight * reps
                    if vol > historical_best_volume:
                        historical_best_volume = vol
                        historical_best_weight = weight

    today_volume = today_best_weight * today_best_reps

    if today_volume > historical_best_volume:
        return {
            "is_pr": True,
            "value": f"{today_best_weight}kg × {today_best_reps}",
            "previous_best": f"{historical_best_weight}kg",
            "previous_best_volume": historical_best_volume,
        }

    return {"is_pr": False}
```

**Performance note:** PR detection scans historical TrainingEvents. For users with many sessions, this could be slow. Optimization: maintain a `pr_records` dict in TrainingMemory, updated by the nightly job. For v1, the scan is fine.

---

### Section 3: Muscle Group Distribution

**What to display:** Spider/radar chart with 6 axes showing relative volume per muscle group for this session.

**How to compute (code, no LLM):**

```python
# Hardcoded exercise-to-muscle mapping (extensible)
EXERCISE_MUSCLE_MAP = {
    "bench press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "incline bench": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "incline dumbbell press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "overhead press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "shoulder press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "lateral raises": {"shoulders": 0.9, "arms": 0.1},
    "tricep pushdowns": {"arms": 0.9, "chest": 0.1},
    "tricep extensions": {"arms": 0.9, "chest": 0.1},
    "bicep curls": {"arms": 1.0},
    "pull-ups": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "lat pulldowns": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "barbell rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
    "deadlift": {"back": 0.3, "legs": 0.4, "core": 0.3},
    "romanian deadlift": {"legs": 0.5, "back": 0.3, "core": 0.2},
    "squats": {"legs": 0.6, "core": 0.2, "back": 0.2},
    "front squat": {"legs": 0.6, "core": 0.3, "shoulders": 0.1},
    "leg press": {"legs": 0.9, "core": 0.1},
    "lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
    "walking lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
    "leg curls": {"legs": 1.0},
    "leg extensions": {"legs": 1.0},
    "calf raises": {"legs": 1.0},
    "planks": {"core": 0.9, "shoulders": 0.1},
    "crunches": {"core": 1.0},
    "face pulls": {"back": 0.4, "shoulders": 0.4, "arms": 0.2},
    "cable flies": {"chest": 0.8, "shoulders": 0.2},
    "dips": {"chest": 0.4, "triceps": 0.4, "shoulders": 0.2},
    "push-ups": {"chest": 0.4, "triceps": 0.3, "shoulders": 0.2, "core": 0.1},
}

# Aggregate into 6 display categories
DISPLAY_GROUPS = {
    "chest": ["chest"],
    "back": ["back"],
    "shoulders": ["shoulders"],
    "arms": ["arms", "triceps", "biceps"],
    "core": ["core"],
    "legs": ["legs", "glutes", "calves"],
}

def compute_muscle_distribution(exercises):
    """Compute muscle group volume distribution from exercise list."""
    raw_distribution = {}

    for exercise in exercises:
        name = exercise["name"].lower()
        entries = exercise.get("entries", [])

        # Calculate exercise volume
        exercise_volume = 0
        for entry in entries:
            reps = entry.get("reps", 0) or 0
            weight = entry.get("weight", 0) or entry.get("weight_kg", 0) or 0
            if weight > 0:
                exercise_volume += reps * weight
            else:
                exercise_volume += reps * 10  # bodyweight proxy

        # Find best matching exercise in map
        muscle_split = _fuzzy_match_exercise(name)

        for muscle, proportion in muscle_split.items():
            raw_distribution[muscle] = raw_distribution.get(muscle, 0) + (exercise_volume * proportion)

    # Aggregate into display groups
    display = {}
    for group_name, raw_names in DISPLAY_GROUPS.items():
        display[group_name] = sum(raw_distribution.get(n, 0) for n in raw_names)

    # Normalize to 0-100 scale
    max_val = max(display.values()) if display else 1
    if max_val > 0:
        display = {k: round(v / max_val * 100) for k, v in display.items()}

    return display

def _fuzzy_match_exercise(name):
    """Match exercise name to muscle map, with fuzzy fallback."""
    # Exact match
    if name in EXERCISE_MUSCLE_MAP:
        return EXERCISE_MUSCLE_MAP[name]

    # Partial match
    for key, muscles in EXERCISE_MUSCLE_MAP.items():
        if key in name or name in key:
            return muscles

    # Keyword fallback
    if any(w in name for w in ["press", "push", "bench", "fly"]):
        return {"chest": 0.4, "shoulders": 0.3, "arms": 0.3}
    if any(w in name for w in ["row", "pull", "lat", "back"]):
        return {"back": 0.5, "arms": 0.3, "core": 0.2}
    if any(w in name for w in ["squat", "lunge", "leg", "calf"]):
        return {"legs": 0.7, "core": 0.2, "back": 0.1}
    if any(w in name for w in ["curl", "extension", "tricep", "bicep"]):
        return {"arms": 0.9, "shoulders": 0.1}
    if any(w in name for w in ["plank", "crunch", "ab", "core"]):
        return {"core": 0.9, "shoulders": 0.1}

    # Unknown — distribute evenly
    return {"chest": 0.17, "back": 0.17, "shoulders": 0.17, "arms": 0.17, "core": 0.16, "legs": 0.16}
```

**Data source:** Exercise list from `Conversation.workout_state.blocks[].exercises[]`. All code, no LLM, no additional DB query.

---

### Section 4: Session Stats

**What to display and source:**

| Stat | Source Collection | Source Field | Computation |
|---|---|---|---|
| Total Volume (kg) | `TrainingEvent` | `strength_data.total_volume_kg` | Direct read. If null, sum `sets[].weight_kg × sets[].reps` |
| Total Sets | `TrainingEvent` | `strength_data.total_sets` | Direct read. If null, count all sets across exercises |
| Total Reps | `TrainingEvent` | `strength_data.total_reps` | Direct read. If null, sum `sets[].reps` |
| Duration | `Conversation` | `duration_minutes` | Direct read |
| Avg RPE | `TrainingEvent` | `rpe` | Direct read (session-level). Or average per-set RPE if available |
| PRs Hit | Computed | See PR Detection above | Count of exercises where PR was detected |
| Exercises | `Conversation` | `workout_state.total_exercises` | Direct read or count |
| Total Distance (cardio) | `TrainingEvent` | `cardio_data.total_distance_km` | Direct read |
| Avg Pace (cardio) | `TrainingEvent` | Derived from `total_distance_km / total_duration_seconds` | Simple division |

**Query:**

```python
training_event = db["TrainingEvent"].find_one(
    {"conversation_id": str(conversation_id)},
)

stats = {
    "total_volume_kg": training_event.get("strength_data", {}).get("total_volume_kg"),
    "total_sets": training_event.get("strength_data", {}).get("total_sets"),
    "total_reps": training_event.get("strength_data", {}).get("total_reps"),
    "duration_minutes": conversation.get("duration_minutes"),
    "rpe": training_event.get("rpe"),
    "exercise_count": conversation.get("workout_state", {}).get("total_exercises"),
    "total_distance_km": training_event.get("cardio_data", {}).get("total_distance_km"),
}
```

---

### Section 5: Recovery Context

**What to display and source:**

| Element | Source Collection | Source Field | Query |
|---|---|---|---|
| Recovery state + bank score | `RecoveryAssessment` | `bank.balance`, `bank.state` | `find_one({user_id, assessment_date: workout_date})` |
| Readiness recommendation | `RecoveryAssessment` | `readiness.recommendation` | Same doc |
| Sleep last night | `SleepEvent` | `duration_hours`, `sleep_quality` | `find_one({user_id, event_date: {$gte: workout_date_start}})` |
| Energy | `EnergyEvent` | `energy_level` | `find_one({user_id, event_date: {$gte: workout_date_start}})` |
| Soreness | `RecoveryCheckin` | `soreness_areas`, `overall_soreness` | `find_one({user_id, event_date: {$gte: workout_date_start}})` |
| Active pattern | `UserActivePatterns` | `active_patterns[].pattern_id` | `find_one({user_id})`, filter tracking instances |

**Query:**

```python
workout_date = conversation["started_at"]
day_start = workout_date.replace(hour=0, minute=0, second=0)

recovery = db["RecoveryAssessment"].find_one(
    {"user_id": user_id, "assessment_date": {"$gte": day_start, "$lte": workout_date}},
)

sleep = db["SleepEvent"].find_one(
    {"user_id": user_id, "event_date": {"$gte": day_start}},
    sort=[("event_date", -1)],
)

energy = db["EnergyEvent"].find_one(
    {"user_id": user_id, "event_date": {"$gte": day_start}},
    sort=[("event_date", -1)],
)

soreness = db["RecoveryCheckin"].find_one(
    {"user_id": user_id, "event_date": {"$gte": day_start}},
    sort=[("event_date", -1)],
)

context = {
    "recovery_bank": recovery.get("bank", {}).get("balance") if recovery else None,
    "recovery_state": recovery.get("bank", {}).get("state") if recovery else None,
    "sleep_hours": sleep.get("duration_hours") if sleep else None,
    "sleep_quality": sleep.get("sleep_quality") if sleep else None,
    "energy_level": energy.get("energy_level") if energy else None,
    "soreness": soreness.get("overall_soreness") if soreness else None,
    "soreness_areas": soreness.get("soreness_areas", []) if soreness else [],
}
```

**If recovery assessment doesn't exist for that day** (user didn't log sleep, or recovery engine wasn't active yet): show "Recovery data not available for this day" — don't hide the section.

---

### Section 6: Comparison to Similar Sessions

**What to display:** Table comparing this session vs last 2-3 similar sessions on volume, duration, RPE, sets.

**How to find "similar sessions":**

```python
def get_similar_sessions(user_id, training_name, training_type, conversation_id, limit=3):
    """Find recent similar sessions for comparison."""

    query = {
        "user_id": user_id,
        "conversation_id": {"$ne": str(conversation_id)},
    }

    # Try matching by training_name first (most specific)
    if training_name:
        query["training_name"] = {"$regex": training_name, "$options": "i"}
        results = list(db["TrainingEvent"].find(
            query, sort=[("event_date", -1)], limit=limit,
        ))
        if results:
            return results

    # Fallback: match by training_type
    if training_type:
        query.pop("training_name", None)
        query["training_type"] = training_type
        results = list(db["TrainingEvent"].find(
            query, sort=[("event_date", -1)], limit=limit,
        ))
        if results:
            return results

    # Last fallback: just get recent training events
    query = {
        "user_id": user_id,
        "conversation_id": {"$ne": str(conversation_id)},
    }
    return list(db["TrainingEvent"].find(
        query, sort=[("event_date", -1)], limit=limit,
    ))
```

**Build comparison table:**

```python
def build_comparison(today_event, similar_sessions):
    rows = []

    today_vol = today_event.get("strength_data", {}).get("total_volume_kg", 0)
    today_dur = today_event.get("duration_minutes", 0)
    today_rpe = today_event.get("rpe", 0)
    today_sets = today_event.get("strength_data", {}).get("total_sets", 0)

    for session in similar_sessions:
        date = session["event_date"].strftime("%b %d")
        vol = session.get("strength_data", {}).get("total_volume_kg", 0)
        dur = session.get("duration_minutes", 0)
        rpe = session.get("rpe", 0)
        sets = session.get("strength_data", {}).get("total_sets", 0)

        rows.append({
            "date": date,
            "volume": vol,
            "duration": dur,
            "rpe": rpe,
            "sets": sets,
        })

    # Compute trend
    volumes = [r["volume"] for r in rows]
    trend = "up" if today_vol > (sum(volumes) / len(volumes)) else "down" if today_vol < (sum(volumes) / len(volumes)) else "stable"

    return {
        "today": {"volume": today_vol, "duration": today_dur, "rpe": today_rpe, "sets": today_sets},
        "history": rows,
        "volume_trend": trend,
    }
```

---

### Section 7: User Comments

**What to display:** Quotes from the user during the workout about how they felt.

**Data source:** `Conversation.transcript.speech_chunks` — filter user utterances containing feeling-related keywords.

```python
FEELING_KEYWORDS = [
    "felt", "feel", "feeling", "strong", "weak", "heavy", "light",
    "struggled", "easy", "hard", "tough", "great", "terrible",
    "tired", "energetic", "sore", "tight", "pain", "hurt",
    "couldn't", "can't", "pr", "personal record", "best",
    "worst", "grind", "smooth", "crisp", "sluggish",
    "taking it easy", "deload", "light day", "recovery",
]

def extract_user_comments(conversation):
    comments = []
    for chunk in conversation.get("transcript", {}).get("speech_chunks", []):
        speaker = chunk.get("speaker") if isinstance(chunk, dict) else getattr(chunk, "speaker", None)
        text = chunk.get("text", "") if isinstance(chunk, dict) else getattr(chunk, "text", "")

        if speaker == "user" and text:
            if any(kw in text.lower() for kw in FEELING_KEYWORDS):
                comments.append(text)

    return comments[:10]
```

**No additional DB query needed.** Comments come from the same Conversation document.

---

## Complete API Response Structure

The endpoint `GET /v2/workouts/{conversation_id}` returns:

```json
{
    "session_header": {
        "name": "Push Day",
        "date": "2026-03-25",
        "duration_minutes": 62,
        "total_volume_kg": 4200,
        "total_distance_km": null,
        "exercise_count": 5,
        "set_count": 18,
        "session_quality": "strong",
        "pr_count": 1
    },

    "performance_summary": {
        "key_observation": "You nearly matched your bench PR...",
        "summary": "Strong push day. Bench press 4x8 at 50kg...",
        "volume_vs_baseline": "+12% above last 3 push days",
        "session_quality": "strong",
        "limiting_factors": [],
        "was_intentional_light": false
    },

    "exercises": [
        {
            "name": "Bench Press",
            "status": "completed",
            "entries": [
                {"reps": 8, "weight": "50kg", "rpe": null},
                {"reps": 8, "weight": "50kg", "rpe": null},
                {"reps": 8, "weight": "50kg", "rpe": null},
                {"reps": 7, "weight": "50kg", "rpe": 9}
            ],
            "notes": null,
            "comparison": {
                "history": [
                    {"date": "Mar 18", "sets": "4×8", "weight": "47.5kg", "change": "+2.5kg"},
                    {"date": "Mar 11", "sets": "4×8", "weight": "45kg", "change": "+5kg"}
                ],
                "is_new_exercise": false
            },
            "pr": {
                "is_pr": true,
                "value": "50kg × 8",
                "previous_best": "47.5kg × 8"
            }
        }
    ],

    "muscle_distribution": {
        "chest": 85,
        "back": 0,
        "shoulders": 60,
        "arms": 45,
        "core": 15,
        "legs": 0,
        "primary_text": "Primary: Chest, Shoulders. Secondary: Arms (triceps)."
    },

    "session_stats": {
        "total_volume_kg": 4200,
        "total_sets": 18,
        "total_reps": 142,
        "duration_minutes": 62,
        "avg_rpe": 7.5,
        "prs_hit": 1,
        "exercises": 5
    },

    "recovery_context": {
        "bank_score": 72,
        "bank_state": "moderate",
        "sleep_hours": 7.5,
        "sleep_quality": 8,
        "energy_level": 7,
        "soreness": null,
        "available": true
    },

    "session_comparison": {
        "today": {"volume": 4200, "duration": 62, "rpe": 7.5, "sets": 18},
        "history": [
            {"date": "Mar 18", "volume": 3750, "duration": 58, "rpe": 7.0, "sets": 16},
            {"date": "Mar 11", "volume": 3500, "duration": 55, "rpe": 7.5, "sets": 15}
        ],
        "volume_trend": "up"
    },

    "user_comments": [
        "Felt strong today",
        "Last two sets were a grind on bench"
    ]
}
```

---

## Collections Queried Per Request

| Collection | Queries | Purpose |
|---|---|---|
| `Conversation` | 1 | Main workout data: workout_state, performance_summary, transcript, duration |
| `TrainingEvent` | 1 + N | Today's event + N queries for exercise history (N = number of exercises) |
| `RecoveryAssessment` | 1 | That day's recovery state |
| `SleepEvent` | 1 | Sleep before workout |
| `EnergyEvent` | 1 | Energy before workout |
| `RecoveryCheckin` | 1 | Soreness before workout |

Total: ~8-12 queries depending on number of exercises. All indexed by `user_id` + date fields. Should complete in <100ms.

---

## Date Navigation

Any historical workout is viewable. Same endpoint, different `conversation_id`. The `conversation_id` comes from:

```python
# Get all workouts for a specific date
workouts = db["Conversation"].find(
    {
        "user_id": user_id,
        "mode": "workout",
        "started_at": {"$gte": date_start, "$lte": date_end},
    },
    {"_id": 1, "workout_state.blocks.name": 1, "duration_minutes": 1, "started_at": 1},
    sort=[("started_at", -1)],
)
```

---

## Backend Changes Needed

**None for core data.** Everything is stored. The only new code needed:

1. **API endpoint** (`GET /v2/workouts/{conversation_id}`) — assembles the response from queries above
2. **Exercise muscle map** — hardcoded lookup table (shown above), can live in a utility module
3. **PR detection helper** — simple comparison function (shown above)
4. **Exercise comparison helper** — query + format function (shown above)

No schema changes. No new collections. No LLM calls at query time. Pure read + simple code computation.

---

## Summary of Decisions

| Decision | Choice |
|---|---|
| Home screen card | Session name + stats + PR badge + quality. Multiple workouts = list |
| Detail screen | 7 sections: performance summary, exercises, muscle chart, stats, recovery context, comparison, comments |
| Exercise breakdown | Expandable cards with set-by-set + comparison + PR + notes |
| Muscle group chart | Spider/radar, 6 axes, hardcoded exercise→muscle map, no LLM |
| PR detection | Computed at query time from historical TrainingEvents |
| Exercise comparison | Query last 2-3 occurrences of same exercise name |
| Recovery context | Query RecoveryAssessment + morning events for that date |
| Session comparison | Query last 2-3 similar sessions by name/type |
| User comments | Extracted from transcript via keyword filter |
| API response | Single endpoint returns all sections pre-assembled |
| Query count | 8-12 per request, all indexed, <100ms expected |
| Backend changes | API endpoint + helper functions only. No schema changes |
