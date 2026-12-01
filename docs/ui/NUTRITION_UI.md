# Nutrition — Complete UI & API Specification

> **What this file is:** The complete specification for the nutrition view — home screen card, detail screen, meal logging, and all data fields. Every query, every section, every field mapped for direct frontend implementation.
>
> **Key advantage:** No custom summary endpoint needed. The client fetches today's events + protein progress, computes totals locally. Two queries power the entire screen.

---

## Home Screen Nutrition Card

### What to display:

A **protein ring** — circular progress indicator showing protein consumed vs target.

| Element | Source | How |
|---|---|---|
| Protein consumed (grams) | `GET /v2/protein/progress` | `consumed_g` |
| Protein target (grams) | `GET /v2/protein/progress` | `target_g` |
| Progress percentage | `GET /v2/protein/progress` | `progress_percentage` (0-100, capped) |
| Target met | `GET /v2/protein/progress` | `target_met` (boolean) |
| Ring color | Derived | Green if `target_met`, yellow if >50%, red if <50% |

### Query for the card:

```python
# ONE query — protein progress for today
progress = GET /v2/protein/progress

# Response:
{
    "date": "2026-03-27",
    "consumed_g": 85.2,
    "target_g": 120.0,
    "target_met": false,
    "progress_percentage": 71.0,
    "meal_count": 3
}
```

**If `target_g` is null:** User hasn't set a protein target. Show a prompt: "Set your daily protein goal" with a tap action to set it.

**Total queries: 1.**

### Card interaction:

Tap → navigates to the full Nutrition Detail Screen.

---

## Full Nutrition Detail Screen

### Data sources:

The screen needs exactly **2 API calls**:

```
1. GET /v2/protein/progress           → protein ring + target data
2. GET /v2/modules/nutrition/events?start_date=<today>&end_date=<today>  → today's meal list
```

All macro totals (calories, carbs, fat) are computed client-side by summing across the events list.

---

## Detail Screen Sections — Field Mapping

### Section 1: Protein Ring (Hero Element)

The same protein ring from the home card, but larger and with more detail.

| Element | Source | Field / Computation |
|---|---|---|
| Protein consumed | Protein progress API | `consumed_g` |
| Protein target | Protein progress API | `target_g` |
| Ring fill percentage | Protein progress API | `progress_percentage` |
| Target met indicator | Protein progress API | `target_met` |
| Remaining grams | Client computed | `target_g - consumed_g` (show only if not met) |
| Meal count | Protein progress API | `meal_count` |

**Ring colors:**
- Green: `target_met == true`
- Yellow: `progress_percentage >= 50`
- Red: `progress_percentage < 50`
- Grey: `target_g == null` (no target set)

**Tap on target area:** Opens target setting — calls `PUT /v2/protein/target` with `{ "target_g": <value> }`.

**Computation:** None. Direct read from protein progress response.

---

### Section 2: Daily Macro Summary

Displayed as 3 compact stat cards below the protein ring: **Calories**, **Carbs**, **Fat**.

| Element | Source | Computation |
|---|---|---|
| Total calories | Events list | `sum(event.total_calories for event in today_events)` |
| Total carbs (g) | Events list | `sum(event.total_carbs_g for event in today_events)` |
| Total fat (g) | Events list | `sum(event.total_fat_g for event in today_events)` |
| Macro split (%) | Client computed | `protein_cal = protein_g * 4; carb_cal = carbs_g * 4; fat_cal = fat_g * 9; total = protein_cal + carb_cal + fat_cal; pct = each / total * 100` |

**Computation:** Client-side sum from events list. No additional query.

**Display format:**

```
Calories        Carbs           Fat
1,840           210g            62g
```

**If no events:** Show all zeros — `0 cal, 0g, 0g`.

---

### Section 3: Today's Meals (Event List)

Scrollable list of all nutrition events logged today, grouped by meal type.

**Query:**

```python
# Existing CRUD route — no new endpoint needed
events = GET /v2/modules/nutrition/events?start_date={today_start}&end_date={today_end}

# Returns EventListResponse:
{
    "events": [...],
    "count": 4
}
```

**Grouping order:** breakfast → lunch → snack → pre_workout → post_workout → dinner → other

**Per-meal card fields:**

| Element | Source Field | Notes |
|---|---|---|
| Meal name | `meal_name` | LLM-generated name like "Scrambled Eggs with Toast". Falls back to `meal_description` or first food name |
| Meal type badge | `meal_type` | "Breakfast", "Lunch", etc. Color-coded |
| Total calories | `total_calories` | "320 cal" |
| Total protein | `total_protein_g` | "18g protein" |
| Meal time | `meal_time` or `event_date` | "8:30 AM" — use `meal_time` if set, otherwise extract time from `event_date` |
| Thumbnail image | `images[0]` | Show first image if exists. Placeholder icon if no image |
| Processing indicator | `processing_status` | If "processing" → show spinner/shimmer. If "failed" → show retry icon |
| Logged via | `logged_via` | Small icon: camera (image), mic (voice), keyboard (text), pencil (manual) |
| Food items preview | `foods[0..2].food_name` | "Eggs, Toast, Coffee" — first 3 food names, comma-separated |

**Tap on meal card:** Expands or navigates to meal detail (Section 4).

**Empty state:** "No meals logged today. Tap + to log your first meal."

**Computation:** None. Direct read from event fields.

---

### Section 4: Meal Detail (Expanded / Drill-down)

When user taps a meal card, show the full breakdown.

| Element | Source Field | Notes |
|---|---|---|
| Meal name | `meal_name` | Header |
| Meal image(s) | `images` | Full-size image carousel if multiple |
| Total calories | `total_calories` | Large number |
| Total macros | `total_protein_g`, `total_carbs_g`, `total_fat_g` | Bar or pill display |

**Per-food-item breakdown table:**

| Element | Source Field | Notes |
|---|---|---|
| Food name | `foods[].food_name` | "Scrambled Eggs" |
| Quantity | `foods[].quantity` or `foods[].quantity_in_grams` | "2 eggs" or "120g" |
| Calories | `foods[].calories` | Per-item calories |
| Protein | `foods[].protein_g` | Per-item |
| Carbs | `foods[].carbs_g` | Per-item |
| Fat | `foods[].fat_g` | Per-item |
| Calories per 100g | `foods[].calories_per_100g` | Reference density — optional display |

**Context fields (if available):**

| Element | Source Field | Notes |
|---|---|---|
| Where eaten | `meal_context` | "Home cooked", "Restaurant", etc. |
| Eating speed | `eating_speed` | "Normal", "Fast", etc. |
| Who with | `who_with` | "Family", "Alone", etc. |
| Hunger before | `hunger_before` | 1-10 scale |
| Satiety after | `satiety_after` | 1-10 scale |
| User notes | `notes` | Free text |

**Computation:** None. All direct reads from the event document.

---

### Section 5: Floating Action Button (Log Meal)

Persistent FAB at bottom-right of the nutrition screen.

**Tap opens a bottom sheet with logging options:**

| Option | Action | API Call |
|---|---|---|
| Take Photo | Open camera → capture → upload | `POST /v2/nutrition/analyze` with image(s) |
| Choose from Gallery | Pick image(s) → upload | `POST /v2/nutrition/analyze` with image(s) |
| Type Meal | Text input field | `POST /v2/nutrition/analyze` with description only |
| Quick Log (voice) | Opens voice conversation | Standard conversation → post-conversation extraction |

**API for image/text logging:**

```
POST /v2/nutrition/analyze
Content-Type: multipart/form-data

Fields:
  images[]         — 0-4 image files (max 1MB each)
  description      — optional text description
  meal_type        — optional: breakfast/lunch/dinner/snack/pre_workout/post_workout/other
  user_id          — from auth token
```

**Response (immediate — async processing):**

```json
{
    "event_id": "6601abc...",
    "status": "processing",
    "message": "Food analysis started"
}
```

**After submission:**
1. Add a shimmer/skeleton card to the meal list with `status: processing`
2. Poll `GET /v2/nutrition/events/{event_id}/status` every 3-5 seconds
3. When `status == "completed"`, replace shimmer with full meal card
4. When `status == "failed"`, show error with retry option

**Polling endpoint:**

```
GET /v2/nutrition/events/{event_id}/status

Response (processing):
{
    "event_id": "6601abc...",
    "status": "processing"
}

Response (completed):
{
    "event_id": "6601abc...",
    "status": "completed",
    "total_calories": 315.0,
    "total_protein_g": 18.5,
    "total_carbs_g": 28.0,
    "total_fat_g": 16.2,
    "meal_name": "Scrambled Eggs with Toast",
    "foods": [...]
}

Response (failed):
{
    "event_id": "6601abc...",
    "status": "failed",
    "error": "Food analysis failed: ..."
}
```

---

## Protein Target Setting

### Flow:

User taps the protein ring target area (or "Set goal" prompt on first use).

**Input:** Number picker or text field — protein target in grams.

**API call:**

```
PUT /v2/protein/target
Content-Type: application/json

{
    "target_g": 120.0
}

Response:
{
    "status": "updated",
    "target_g": 120.0
}
```

**After setting:** Protein ring immediately updates with the new target. Progress percentage recalculates.

**Validation:** `target_g` must be > 0. Frontend should suggest reasonable range (50-250g) but not hard-restrict.

---

## Protein History (Optional Drill-Down)

User taps on the protein ring or a "History" link to see multi-day protein tracking.

**Query:**

```
GET /v2/protein/history?days=14

Response:
{
    "days_requested": 14,
    "count": 12,
    "records": [
        {
            "date": "2026-03-14",
            "consumed_g": 98.5,
            "target_g": 120.0,
            "target_met": false,
            "meal_count": 4
        },
        {
            "date": "2026-03-15",
            "consumed_g": 132.0,
            "target_g": 120.0,
            "target_met": true,
            "meal_count": 3
        },
        ...
    ]
}
```

**Display:** Bar chart or calendar view. Each day colored green (met) or red (not met). Missing days shown as grey (no data).

**Computation:** None. Direct read.

---

## Date Navigation

User can view nutrition for any date, not just today.

**How:** Date picker or swipe left/right to change date.

**Queries change to:**

```
GET /v2/modules/nutrition/events?start_date={selected_date_start}&end_date={selected_date_end}
```

Protein progress is for today only (from `/v2/protein/progress`). For historical dates, compute totals from the events list client-side.

---

## Complete API Response Structure — Today's Nutrition Event

```json
{
    "id": "6601abc...",
    "user_id": "user_123",
    "module": "nutrition",
    "event_date": "2026-03-27T13:30:00Z",
    "logged_via": "image",

    "meal_type": "lunch",
    "meal_time": "1:30 PM",
    "meal_name": "Grilled Chicken with Brown Rice",
    "meal_description": null,

    "foods": [
        {
            "food_name": "Grilled Chicken Breast",
            "local_name": null,
            "brand_name": null,
            "calories_per_100g": 165.0,
            "quantity_in_grams": 200.0,
            "quantity": "1 breast",
            "calories": 330.0,
            "protein_g": 62.0,
            "carbs_g": 0.0,
            "fat_g": 7.2,
            "fiber_g": 0.0,
            "major_ingredients": ["meats"],
            "preparation_method": ["grilling"],
            "problematic_ingredients": []
        },
        {
            "food_name": "Brown Rice",
            "local_name": null,
            "brand_name": null,
            "calories_per_100g": 112.0,
            "quantity_in_grams": 180.0,
            "quantity": "1 cup cooked",
            "calories": 201.6,
            "protein_g": 4.5,
            "carbs_g": 42.0,
            "fat_g": 1.8,
            "fiber_g": 3.5,
            "major_ingredients": ["whole_grains"],
            "preparation_method": ["boiling"],
            "problematic_ingredients": []
        }
    ],

    "total_calories": 531.6,
    "total_protein_g": 66.5,
    "total_carbs_g": 42.0,
    "total_fat_g": 9.0,

    "images": ["https://calorify-images.s3.amazonaws.com/nutrition/abc123.jpg"],
    "processing_status": "completed",
    "is_food": true,

    "hunger_before": 7,
    "satiety_after": 8,
    "meal_context": "home_cooked",
    "eating_speed": "normal",
    "who_with": "alone",
    "notes": null
}
```

---

## Collections Queried Per Screen

| Collection | Queries | Purpose |
|---|---|---|
| `DailyProteinTracking` | 1 | Protein progress (consumed, target, met) |
| `CalorieEvent` | 1 | Today's nutrition events (all meals) |

**Total: 2 queries. Both indexed by `user_id` + date. Should complete in <20ms.**

Client-side computation: sum `total_calories`, `total_protein_g`, `total_carbs_g`, `total_fat_g` across events. Trivial.

---

## All API Endpoints Used by Nutrition Screen

| Endpoint | Method | Purpose | New? |
|---|---|---|---|
| `/v2/protein/progress` | GET | Today's protein consumed vs target | No (built) |
| `/v2/protein/target` | PUT | Set daily protein target | No (built) |
| `/v2/protein/history` | GET | Multi-day protein tracking | No (built) |
| `/v2/modules/nutrition/events` | GET | Today's meal list (CRUD route) | No (auto-generated) |
| `/v2/nutrition/analyze` | POST | Log meal via image/text (async) | No (built) |
| `/v2/nutrition/events/{id}/status` | GET | Poll for analysis completion | No (built) |
| `/v2/modules/nutrition/events/{id}` | DELETE | Delete a logged meal | No (auto-generated) |
| `/v2/modules/nutrition/events/{id}` | PUT | Edit a logged meal | No (auto-generated) |

**All endpoints already exist. Zero new backend work needed for the nutrition UI.**

---

## What Each Macro Value Means — User-Facing Definitions

Accessible via an info button on the nutrition screen.

**Calories:** Total energy from food. Your body burns calories for everything — breathing, walking, exercising. Eating more than you burn leads to weight gain; less leads to weight loss. This number is the total across all meals logged today.

**Protein:** Building blocks for muscle. Critical for recovery after training. Your daily target reflects how much protein your body needs based on your activity level and goals. Sources: meat, fish, eggs, dairy, protein shakes, legumes.

**Carbohydrates:** Your body's preferred fuel source, especially for high-intensity exercise. Sources: rice, bread, pasta, fruits, oats. Not all carbs are equal — whole grains are better than refined.

**Fat:** Essential for hormones, brain function, and absorbing vitamins. Sources: oils, nuts, avocado, cheese, fatty fish. 1g of fat = 9 calories (vs 4 for protein/carbs), so small amounts add up.

**Macro Split:** The percentage of your calories coming from each macro. A typical split for active individuals: 30% protein, 40% carbs, 30% fat — but this varies by goals.

---

## Meal Edit & Delete

### Edit a meal:

User taps a meal card → meal detail → edit button.

Editable fields: `meal_type`, `foods` (add/remove/change), `notes`, `hunger_before`, `satiety_after`, `meal_context`.

**API call:**

```
PUT /v2/modules/nutrition/events/{event_id}
Content-Type: application/json

{
    "updates": {
        "meal_type": "lunch",
        "total_protein_g": 45.0,
        "notes": "Added extra chicken"
    }
}
```

**Protein sync:** If `total_protein_g` changes, the `NutritionService.update()` automatically adjusts the daily protein tracking (removes old value, adds new value).

### Delete a meal:

User swipes or taps delete on a meal card.

**API call:**

```
DELETE /v2/modules/nutrition/events/{event_id}
```

**Protein sync:** `NutritionService.delete()` automatically removes the meal's protein contribution from the daily total. The protein ring updates on next refresh.

---

## Summary of All Decisions

| Decision | Choice |
|---|---|
| Home screen card | Protein ring — consumed vs target, color-coded |
| Summary endpoint | Not needed — client sums from events |
| Macro display | Calories + Carbs + Fat below protein ring |
| Meal list grouping | By meal_type (breakfast → dinner) |
| Meal card info | Name, calories, protein, time, thumbnail, source icon |
| Meal detail | Full food item breakdown table + context fields |
| Meal logging | FAB → camera / gallery / text / voice options |
| Processing | Async — shimmer card → poll → replace with result |
| Protein target | User-set via ring tap, stored in UserProteinTarget |
| Protein history | Bar chart / calendar, colored by target_met |
| Date navigation | Date picker, queries change to selected date |
| Delete/edit sync | Protein tracking auto-adjusts via service hooks |
| New endpoints needed | Zero — all already built |
| Queries per screen | 2 total, <20ms expected |
