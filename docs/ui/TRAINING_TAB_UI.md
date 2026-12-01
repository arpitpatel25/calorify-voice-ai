# Training Tab — Complete UI & API Specification

> **What this file is:** The complete specification for the Training tab in the bottom navigation — the parent screen that houses recent workouts, routines, and training analytics. Every section, every query, every field mapped for direct frontend implementation.
>
> **Related docs:**
> - `WORKOUT_VIEW_UI.md` — individual workout detail screen (tap on any session)
> - `TRAINING_ANALYTICS_UI.md` — analytics charts and trends (computed client-side from events)
>
> **Key principle:** This is the training hub. "Training is the center, everything else serves it."

---

## Bottom Navigation Structure

The Training tab is one of the main tabs in the bottom navigation bar:

```
[ Home ]  [ Training ]  [ Nutrition ]  [ Voice ]  [ Profile ]
```

The Training tab contains three sub-sections, navigable via top tabs or segments:

```
┌──────────────────────────────────────────┐
│  [ Workouts ]  [ Routines ]  [ Analytics ]│
├──────────────────────────────────────────┤
│                                          │
│           Content area                   │
│                                          │
└──────────────────────────────────────────┘
```

---

## Section 1: Workouts (Default View)

### What to display:

A chronological list of all training sessions, grouped by week or date. Most recent first.

### API Call:

```
GET /v2/modules/training/events?limit=50
```

For date-filtered views:
```
GET /v2/modules/training/events?start_date={start}&end_date={end}&limit=50
```

### Workout List — Per-Session Card

| Element | Source Field | Notes |
|---|---|---|
| Session name | `training_name` | "Push Day A", "Easy Run", "Leg Day" |
| Training type | `training_type` | "strength" / "cardio" — badge with icon |
| Date | `event_date` | "Mon, Mar 22" — grouped by week |
| Time | `event_date` | "4:30 PM" |
| Duration | `duration_minutes` | "60 min" |
| Exercise count | `len(exercises)` | "5 exercises" (strength) or distance (cardio) |
| Key stat | Derived | Strength: total volume (sets × reps × weight). Cardio: distance + pace |
| Logged via | `logged_via` | Icon: mic (workout_mode), pencil (manual) |

**Strength session key stat:**
```dart
// Total volume = sum of (reps × weight) across all sets across all exercises
int totalVolume = 0;
for (var exercise in event['exercises']) {
    for (var entry in exercise['entries']) {
        totalVolume += (entry['reps'] ?? 0) * (entry['weight_kg'] ?? 0);
    }
}
// Display: "12,450 kg total volume"
```

**Cardio session key stat:**
```dart
// Distance from first exercise entry
var entry = event['exercises'][0]['entries'][0];
// Display: "10 km · 5:24/km" or "800m swim · 30 min"
```

### Week Grouping

Group sessions by week:

```
This Week
  Mon, Mar 29  Push Day A     Strength  5 exercises  12,800 kg

Last Week
  Sun, Mar 28  Recovery Swim  Cardio    600m  25 min
  Sat, Mar 27  Long Run       Cardio    12 km  5:20/km
  Fri, Mar 26  Leg Day        Strength  5 exercises  11,200 kg
  Wed, Mar 24  Pull Day B     Strength  5 exercises  13,500 kg
  Tue, Mar 23  Run + Intervals Cardio   6 km  5:00/km
  Mon, Mar 22  Push Day A     Strength  5 exercises  12,600 kg

2 Weeks Ago
  ...
```

### Week Summary Header

At the top of each week group, show a mini summary:

| Element | Computation | Notes |
|---|---|---|
| Sessions count | Count events in that week | "6 sessions" |
| Strength / Cardio split | Count by `training_type` | "4 strength · 2 cardio" |
| Total volume | Sum across strength sessions | "50,100 kg" |
| Total distance | Sum across cardio sessions | "28 km" |

### Tap Action

Tap on any session card → navigate to **Workout Detail Screen** (`WORKOUT_VIEW_UI.md`).

### Empty State

"No workouts logged yet. Start tracking your workouts via voice or log manually."

### Filters (Optional)

- **Type filter:** All / Strength / Cardio
- **Date range:** This week / Last 2 weeks / Last month / Custom

---

## Section 2: Routines

### What to display:

The user's saved workout routines — templates they follow for each training day.

### API Call:

```
GET /v2/routines
```

### Routine List — Per-Routine Card

| Element | Source Field | Notes |
|---|---|---|
| Name | `name` | "Push Day A" |
| Description | `description` | "Chest, shoulders, triceps" |
| Tags | `tags` | Pill badges: "push", "upper", "strength" |
| Times completed | `times_completed` | "Completed 2 times" |
| Last used | `last_used_at` | "Last used 3 days ago" — relative time |
| Exercise count | Count of steps across all blocks | "5 exercises across 2 blocks" |

### Tap Action

Tap on routine card → expands to show **Routine Detail** (blocks + exercises).

### Routine Detail (Expanded View)

| Element | Source Field | Notes |
|---|---|---|
| Name | `name` | Header |
| Description | `description` | Subtitle |
| Tags | `tags` | Pill badges |

**Per-block display:**

```
MAIN
  ┌─────────────────────────────────┐
  │ Bench Press                     │
  │ 4 sets · 6-10 reps · 80-90kg   │
  │ Rest: 2 min                     │
  │ Progressive overload            │
  ├─────────────────────────────────┤
  │ Overhead Press                  │
  │ 3 sets · 8-10 reps · 50-57.5kg │
  │ Rest: 90s                       │
  └─────────────────────────────────┘

ACCESSORIES
  ┌─────────────────────────────────┐
  │ Tricep Pushdowns                │
  │ 3 sets · 12-15 reps · 25-30kg  │
  │ Rest: 60s                       │
  └─────────────────────────────────┘
```

**Per-exercise display — show whichever fields exist:**

| Field | Source | Show when |
|---|---|---|
| Exercise name | `steps[].exercise_name` | Always |
| Sets | `steps[].sets` | Strength/intervals |
| Reps | `steps[].reps` | Strength |
| Weight | `steps[].weight` | Strength |
| Distance | `steps[].distance` | Cardio/swimming |
| Pace | `steps[].pace` | Cardio/swimming |
| Duration | `steps[].duration` | Timed exercises |
| Rest | `steps[].rest_between_sets` | If set |
| Intensity | `steps[].intensity` | If set |
| Notes | `steps[].notes` | If set |

**Display logic:** Build a description string from non-null fields. Examples:
- Strength: "4 sets · 8-12 reps · 80-90kg"
- Cardio: "10km · 5:30/km pace"
- Timed: "3 sets · 60 seconds"
- Swimming: "800m · 30 min · easy"

### Routine Actions (from detail view)

| Action | Button | What happens |
|---|---|---|
| Edit | Edit icon (top right) | Opens Edit Routine screen |
| Duplicate | "Duplicate" button | Calls `POST /v2/routines/{id}/duplicate`, shows new copy |
| Delete | "Delete" button (destructive) | Confirm dialog → `DELETE /v2/routines/{id}` |

---

### Creating a Routine

**Trigger:** "Create Routine" button at top of Routines tab.

**The form uses free-text input — user types naturally, LLM parses into structured data.**

#### Step 1: Basic Info

```
┌──────────────────────────────────────┐
│ Routine Name*                        │
│ [Push Day A____________________]     │
│                                      │
│ Description                          │
│ [Chest, shoulders, triceps_____]     │
│                                      │
│ Tags (tap to add)                    │
│ [push] [upper] [strength] [+]       │
└──────────────────────────────────────┘
```

#### Step 2: Add Blocks and Exercises

```
┌──────────────────────────────────────┐
│ Block Name                           │
│ [Main________________________]       │
│                                      │
│ ┌── Exercise 1 ──────────────────┐   │
│ │ Exercise*                      │   │
│ │ [bench press_________________] │   │
│ │                                │   │
│ │ Target*                        │   │
│ │ [4x8-12 @ 80-90kg, 2 min rest]│   │
│ │ hint: "e.g. 4x10 @ 80kg"      │   │
│ │       "or 5km at 5:30/km"      │   │
│ │       "or 3x60 seconds"        │   │
│ │                                │   │
│ │ Notes (optional)               │   │
│ │ [Progressive overload_________]│   │
│ │                          [🗑️]  │   │
│ └────────────────────────────────┘   │
│                                      │
│ ┌── Exercise 2 ──────────────────┐   │
│ │ Exercise*                      │   │
│ │ [overhead press______________] │   │
│ │                                │   │
│ │ Target*                        │   │
│ │ [3x8-10 @ 50kg______________] │   │
│ │                                │   │
│ │ Notes (optional)               │   │
│ │ [____________________________ ]│   │
│ │                          [🗑️]  │   │
│ └────────────────────────────────┘   │
│                                      │
│ [+ Add Exercise]                     │
└──────────────────────────────────────┘

[+ Add Block]

[Save Routine]
```

**The hint text** in the Target field shows format examples. It adapts or stays generic:
- "e.g. 4x10 @ 80kg" — strength
- "or 5km at 5:30/km" — cardio
- "or 3x60 seconds" — timed

**Minimum requirement:** At least 1 block with 1 exercise (name + target).

#### Step 3: Save Flow (LLM Parse → Review → Store)

When user taps "Save Routine":

1. **Flutter collects** all exercises across all blocks as text:
```json
{
    "exercises": [
        {"exercise_name": "bench press", "target": "4x8-12 @ 80-90kg, 2 min rest", "notes": "Progressive overload"},
        {"exercise_name": "overhead press", "target": "3x8-10 @ 50kg"},
        {"exercise_name": "tricep pushdowns", "target": "3x12-15 @ 25kg, 60s rest"}
    ]
}
```

2. **Flutter calls** `POST /v2/routines/parse`:
```
POST /v2/routines/parse
Body: { "exercises": [...] }

Response:
{
    "steps": [
        {
            "step_id": "a1b2c3d4",
            "exercise_name": "Bench Press",    ← cleaned up by LLM
            "order": 0,
            "sets": 4,
            "reps": "8-12",
            "weight": "80-90kg",
            "rest_between_sets": "2 min",
            "notes": "Progressive overload"
        },
        {
            "step_id": "e5f6g7h8",
            "exercise_name": "Overhead Press",
            "order": 1,
            "sets": 3,
            "reps": "8-10",
            "weight": "50kg"
        },
        {
            "step_id": "i9j0k1l2",
            "exercise_name": "Tricep Pushdowns",
            "order": 2,
            "sets": 3,
            "reps": "12-15",
            "weight": "25kg",
            "rest_between_sets": "60s"
        }
    ],
    "count": 3
}
```

3. **Flutter shows parsed result** for review — the same structured card view as the routine detail (block name, exercise cards with sets/reps/weight/rest).

4. **User reviews.** If it looks correct → tap "Confirm". If not → tap "Back" to edit the text form.

5. **Flutter saves** via `POST /v2/routines`:
```json
{
    "name": "Push Day A",
    "description": "Chest, shoulders, triceps",
    "tags": ["push", "upper", "strength"],
    "blocks": [
        {
            "name": "Main",
            "order": 0,
            "steps": [... parsed steps for this block ...]
        },
        {
            "name": "Accessories",
            "order": 1,
            "steps": [... parsed steps for this block ...]
        }
    ]
}
```

**Important:** The Flutter app must assign each exercise to the correct block based on which block section the user added it under in the form.

---

### Editing a Routine

**Trigger:** Edit icon on routine detail view.

**Editing uses structured fields directly — no LLM needed. User taps individual fields to change them.**

#### Edit Screen Layout

The edit screen shows the routine as structured cards (same as detail view) but each field is tappable/editable:

```
┌──────────────────────────────────────┐
│ Routine Name                         │
│ [Push Day A____________________]     │
│                                      │
│ Description                          │
│ [Chest, shoulders, triceps_____]     │
│                                      │
│ Tags: [push] [upper] [strength] [+]  │
└──────────────────────────────────────┘

MAIN                              [Edit block name]
  ┌─────────────────────────────────┐
  │ Bench Press              [🗑️]   │
  │ Sets: [4]  Reps: [8-12]        │
  │ Weight: [80-90kg]              │
  │ Rest: [2 min]                   │
  │ Notes: [Progressive overload]   │
  ├─────────────────────────────────┤
  │ Overhead Press           [🗑️]   │
  │ Sets: [3]  Reps: [8-10]        │
  │ Weight: [50-57.5kg]            │
  │ Rest: [90s]                     │
  └─────────────────────────────────┘
  [+ Add Exercise]     [Reorder ↕️]

ACCESSORIES                       [Edit block name]
  ┌─────────────────────────────────┐
  │ Tricep Pushdowns         [🗑️]   │
  │ Sets: [3]  Reps: [12-15]       │
  │ Weight: [25-30kg]              │
  │ Rest: [60s]                     │
  └─────────────────────────────────┘
  [+ Add Exercise]     [Reorder ↕️]

[+ Add Block]

[Save Changes]
```

#### Edit Actions

| Action | How | LLM? | API Call |
|---|---|---|---|
| **Change routine name** | Tap name field → edit text | No | — |
| **Change description** | Tap description → edit text | No | — |
| **Add/remove tag** | Tap tag chip to remove, tap + to add | No | — |
| **Change exercise sets** | Tap sets number → number picker or text | No | — |
| **Change exercise reps** | Tap reps → text field | No | — |
| **Change exercise weight** | Tap weight → text field | No | — |
| **Change exercise rest** | Tap rest → text field | No | — |
| **Change exercise notes** | Tap notes → text field | No | — |
| **Change exercise name** | Tap name → text field | No | — |
| **Delete exercise** | Tap 🗑️ icon → confirm | No | — |
| **Reorder exercises** | Tap "Reorder" → drag and drop within block | No | — |
| **Add exercise to block** | Tap "+ Add Exercise" → text mini-form (name + target) | **Yes** | `POST /v2/routines/parse` (1 exercise only) |
| **Add new block** | Tap "+ Add Block" → name it, then add exercises | **Yes** (for exercises) | `POST /v2/routines/parse` |
| **Delete block** | Swipe block header or long-press → confirm | No | — |
| **Rename block** | Tap block name → edit text | No | — |
| **Save all changes** | Tap "Save Changes" | No | `PUT /v2/routines/{id}` |

**Key principle:** Editing existing fields is direct (no LLM). Only adding NEW exercises uses the LLM parse endpoint.

#### Adding a New Exercise During Edit

When user taps "+ Add Exercise" inside a block:

1. A mini-form appears inline:
```
┌── New Exercise ──────────────────┐
│ Exercise: [____________________] │
│ Target:   [____________________] │
│ Notes:    [____________________] │
│          [Cancel]    [Add]       │
└──────────────────────────────────┘
```

2. User types exercise name + target (same as creation form)
3. Tap "Add" → Flutter calls `POST /v2/routines/parse` with just this one exercise
4. Parsed step appears in the block as a structured card
5. User saves the routine when ready

---

### Duplicating a Routine

**Trigger:** "Duplicate" button on routine detail.

1. Optional: prompt for new name (default: "{original name} (copy)")
2. Call `POST /v2/routines/{id}/duplicate` with `{"new_name": "Push Day B"}`
3. New routine appears in the list
4. User can then edit the duplicate to make changes

**Use case:** Creating A/B split variations, periodized programs, or seasonal adjustments.

---

### Deleting a Routine

**Trigger:** "Delete" button on routine detail (destructive action).

1. Confirm dialog: "Delete Push Day A? This can't be undone."
2. Call `DELETE /v2/routines/{id}`
3. Routine removed from list (soft-deleted/archived on backend)

---

### Empty State

"No routines created yet. Tap + to create your first workout routine."

---

### All Routine API Endpoints

| Endpoint | Method | Purpose | LLM? |
|---|---|---|---|
| `/v2/routines/parse` | POST | Parse text exercises → structured steps | Yes |
| `/v2/routines` | POST | Create routine (with structured blocks/steps) | No |
| `/v2/routines` | GET | List all routines | No |
| `/v2/routines/{id}` | GET | Get routine detail | No |
| `/v2/routines/{id}` | PUT | Update routine | No |
| `/v2/routines/{id}` | DELETE | Archive routine | No |
| `/v2/routines/{id}/duplicate` | POST | Clone routine | No |

### Parse Endpoint Detail

```
POST /v2/routines/parse

Request:
{
    "exercises": [
        {"exercise_name": "bench press", "target": "4x8-12 @ 80kg, 2 min rest", "notes": "progressive overload"},
        {"exercise_name": "running", "target": "10km at 5:30/km"},
        {"exercise_name": "plank", "target": "3x60 seconds"}
    ]
}

Response:
{
    "steps": [
        {"step_id": "a1b2c3d4", "exercise_name": "Bench Press", "order": 0, "sets": 4, "reps": "8-12", "weight": "80kg", "rest_between_sets": "2 min", "notes": "Progressive overload"},
        {"step_id": "e5f6g7h8", "exercise_name": "Running", "order": 1, "distance": "10km", "pace": "5:30/km"},
        {"step_id": "i9j0k1l2", "exercise_name": "Plank", "order": 2, "sets": 3, "duration": "60 seconds"}
    ],
    "count": 3
}
```

The LLM handles all exercise types — strength (sets/reps/weight), cardio (distance/pace), timed (duration), swimming (distance/duration/intensity), intervals (sets/distance/pace/rest). The user doesn't need to know which fields apply — they just type naturally.

---

## Section 3: Analytics

### What to display:

Training trends and statistics computed client-side from the training events.

### API Call:

Same as Workouts tab — uses the cached training events:
```
GET /v2/modules/training/events?start_date={30d_ago}&limit=100
```

All computation happens on the client. See `TRAINING_ANALYTICS_UI.md` for full specification of each analytics section.

### Analytics Sub-Sections

#### 3a: Weekly Volume Trend

Bar chart showing total training volume per week.

```dart
// Group events by week
// For each week: sum(reps × weight) across all strength exercises
// Display as bar chart, one bar per week
```

| Element | Computation | Display |
|---|---|---|
| Per-week volume | Sum of (reps × weight_kg) for all sets | Bar chart |
| Trend arrow | This week vs last week | ↑ +8% or ↓ -5% |
| Average | Total volume / weeks with data | "Avg: 48,000 kg/week" |

#### 3b: Training Frequency

Calendar heatmap or simple count.

| Element | Computation | Display |
|---|---|---|
| Days trained per week | Count unique dates with events | "5 of 7 days" |
| Streak | Consecutive weeks with 4+ sessions | "3 week streak" |
| Split | Count by training_type | "4 strength · 2 cardio" |

#### 3c: Progressive Overload (Per Exercise)

Line chart showing estimated 1RM over time for key compound lifts.

```dart
// Epley formula: e1RM = weight × (1 + reps / 30)
// For each exercise across sessions, calculate best e1RM per session
// Plot over time
```

| Exercise | How to find | e1RM calculation |
|---|---|---|
| Bench Press | `exercises[].exercise_name == "Bench Press"` | Best set's e1RM |
| Squats | `exercises[].exercise_name == "Squats"` | Best set's e1RM |
| Deadlift | `exercises[].exercise_name == "Deadlift"` | Best set's e1RM |

**Display:** Line chart with one line per exercise, x-axis = date, y-axis = e1RM.

#### 3d: PR Board

All-time personal records for each exercise.

```dart
// For each exercise across all events:
// Find the set with highest weight (strength) or longest distance (cardio)
// Display as a list sorted by most recent PR
```

| Element | Computation | Display |
|---|---|---|
| Exercise name | Unique exercise names across all events | "Deadlift" |
| PR value | Highest weight × reps | "157.5 kg × 3 reps" |
| e1RM | Epley formula on PR set | "e1RM: 173 kg" |
| Date achieved | Event date of the PR session | "Mar 24" |

#### 3e: Session Quality Trend (If Available)

If `performance_summary.session_quality` exists on training events (from voice-logged workouts):

| Element | Source | Display |
|---|---|---|
| Quality per session | `performance_summary.session_quality` | "strong" / "normal" / "below_normal" |
| Trend | Color-coded dots over time | Green/yellow/red dots |

**If no performance_summary data:** Don't show this section.

### Analytics Empty State

"Log more workouts to see your training analytics. We need at least 2 weeks of data for meaningful trends."

---

## Complete API Response — Training Event

```json
{
    "id": "6601abc...",
    "user_id": "local_dev_user",
    "module": "training",
    "event_date": "2026-03-22T16:30:00+00:00",
    "logged_via": "workout_mode",

    "training_name": "Push Day A",
    "training_type": "strength",
    "duration_minutes": 60,

    "exercises": [
        {
            "exercise_name": "Bench Press",
            "entries": [
                {"reps": 10, "weight_kg": 80},
                {"reps": 8, "weight_kg": 87.5},
                {"reps": 7, "weight_kg": 87.5},
                {"reps": 6, "weight_kg": 90}
            ]
        },
        {
            "exercise_name": "Overhead Press",
            "entries": [
                {"reps": 10, "weight_kg": 52.5},
                {"reps": 8, "weight_kg": 55},
                {"reps": 7, "weight_kg": 57.5}
            ]
        }
    ]
}
```

**Cardio event:**
```json
{
    "training_name": "Long Run",
    "training_type": "cardio",
    "duration_minutes": 64,

    "exercises": [
        {
            "exercise_name": "Running",
            "entries": [
                {"distance_km": 12, "duration_minutes": 64, "pace": "5:20/km"}
            ]
        }
    ]
}
```

---

## Complete API Response — Routine

```json
{
    "id": "6601abc...",
    "user_id": "local_dev_user",
    "name": "Push Day A",
    "description": "Chest, shoulders, triceps",
    "tags": ["push", "upper", "strength"],
    "blocks": [
        {
            "name": "Main",
            "exercises": [
                {
                    "name": "Bench Press",
                    "target_sets": 4,
                    "target_reps": "6-10",
                    "notes": "Progressive overload"
                },
                {
                    "name": "Overhead Press",
                    "target_sets": 3,
                    "target_reps": "8-10"
                },
                {
                    "name": "Incline Dumbbell Press",
                    "target_sets": 3,
                    "target_reps": "10-12"
                }
            ]
        },
        {
            "name": "Accessories",
            "exercises": [
                {
                    "name": "Tricep Pushdowns",
                    "target_sets": 3,
                    "target_reps": "12-15"
                },
                {
                    "name": "Lateral Raises",
                    "target_sets": 3,
                    "target_reps": "12-15"
                }
            ]
        }
    ],
    "times_completed": 2,
    "last_used_at": null,
    "is_archived": false,
    "created_at": "2026-02-27T00:00:00+00:00",
    "updated_at": "2026-03-29T00:00:00+00:00"
}
```

---

## Collections Queried

| Collection | Queries | Purpose |
|---|---|---|
| `TrainingEvent` | 1 | Workout history (with date/limit filtering) |
| `Routine` | 1 | User's routines list |

**Total: 2 queries. Both cached — shared across Workouts, Routines, and Analytics sub-tabs.**

---

## All API Endpoints Used

| Endpoint | Method | Purpose | Built? |
|---|---|---|---|
| `/v2/modules/training/events` | GET | Workout history | Yes (CRUD) |
| `/v2/modules/training/events/{id}` | GET | Single workout detail | Yes (CRUD) |
| `/v2/routines` | GET | List routines | Yes |
| `/v2/routines` | POST | Create routine | Yes |
| `/v2/routines/{id}` | GET | Routine detail | Yes |
| `/v2/routines/{id}` | PUT | Edit routine | Yes |
| `/v2/routines/{id}` | DELETE | Archive routine | Yes |
| `/v2/routines/{id}/duplicate` | POST | Duplicate routine | Yes |

**All endpoints already built. Zero new backend work needed.**

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Navigation | Training tab in bottom nav with 3 sub-tabs: Workouts, Routines, Analytics |
| Workouts list | Chronological, grouped by week, most recent first |
| Week summary | Session count, strength/cardio split, total volume, total distance |
| Session card | Name, type badge, duration, exercise count or distance, key stat |
| Tap action | → Workout Detail Screen (WORKOUT_VIEW_UI.md) |
| Routines | List with name, description, tags, completion count |
| Routine detail | Block-based exercise list with target sets/reps |
| Routine CRUD | Create, edit, delete, duplicate — all APIs built |
| Analytics | Client-computed from training events — volume trend, frequency, e1RM, PRs |
| New endpoints | Zero — all already built |
| Queries | 2 total (events + routines), cached across sub-tabs |
