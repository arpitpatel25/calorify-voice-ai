# Post-Conversation Pipeline — Implementation Design

This document captures all design decisions for the 4-flow post-conversation pipeline. It should contain everything needed to implement without further design discussions.

---

## Architecture Decisions

| Decision | Choice | Reasoning |
|----------|--------|-----------|
| Sync vs Async | **Async via SQS** | LLM calls are unpredictable in duration. User's session should end immediately. |
| Workers | **Single worker, sequential flows, checkpointing** | Flows are strictly sequential (each depends on previous). One Lambda, 900s timeout. Checkpointing via Conversation document. |
| SQS Message | `{conversation_id, user_id}` only | Worker fetches full Conversation doc from MongoDB. No giant payloads in queue. |
| Queue | `calorify-events-{stage}.fifo` | FIFO with `MessageGroupId = user_id` for per-user serialization. Already defined in `queue.py`. |
| LLM | **GPT-5 via OpenAI** | Accuracy over speed. This is async — no latency constraints. |
| Workout Mode | **Same flows, different context** | Workout state injected as additional context in Flow 1 for training module. All other modules use transcript. No separate flow. |
| Exercise Names | **LLM normalization at extraction** | `exercise_name` (user's words) + `canonical_exercise` (normalized). No canonical exercise table in v1. |
| Pattern Statuses | **3 statuses: tracking, completed, broken** | Merged `active` + `monitoring` into `tracking`. `completed` and `broken` are terminal. |
| Template Status | **NEVER updated by post-conversation** | Exclusively managed by nightly job. Code enforces this — blocks LLM attempts. |

---

## Infrastructure Setup

### SQS Trigger at Session End

**Where:** `calorify/voice/ws_handler.py` (Fargate) and `calorify/voice/session.py`

After `session.end()` is called, enqueue:

```python
from calorify.core.queue import SQSClient

queue = SQSClient()
queue.send_event_job(
    user_id=user_id,
    payload={
        "conversation_id": str(conversation_id),
        "user_id": user_id,
    }
)
```

### Lambda Worker

**File:** `calorify/workers/post_conversation_worker.py`

**serverless-v2.yaml addition:**

```yaml
postConversationWorker:
  name: ${self:service}-${self:provider.stage}-postConversationWorker
  handler: calorify.workers.post_conversation_worker.handler
  timeout: 900
  memorySize: 1024
  events:
    - sqs:
        arn: !GetAtt EventQueue.Arn
        batchSize: 1

# In resources:
EventQueue:
  Type: AWS::SQS::Queue
  Properties:
    QueueName: calorify-events-${self:provider.stage}.fifo
    FifoQueue: true
    ContentBasedDeduplication: false
```

### Worker Structure

```python
def handler(event, context):
    for record in event.get("Records", []):
        body = json.loads(record["body"])
        conversation_id = body["conversation_id"]
        user_id = body["user_id"]

        # Fetch conversation document
        conversation = conversation_repo.get_by_id(conversation_id)

        # Check which flows already completed (checkpointing)
        post_conv = conversation.post_conversation

        # Flow 1: Event Extraction
        if post_conv.event_storage.status != PostProcessingStatus.COMPLETED:
            event_result = run_flow_1(conversation)
            update_conversation(conversation_id, "event_storage", event_result)

        # Flow 2: Pattern Activation (skip if no events)
        if post_conv.pattern_activation.status != PostProcessingStatus.COMPLETED:
            if event_result and event_result.events_stored > 0:
                activation_result = run_flow_2(conversation, event_result)
            else:
                activation_result = skip_flow("no events extracted")
            update_conversation(conversation_id, "pattern_activation", activation_result)

        # Flow 3: Pattern Update (skip if no events)
        if post_conv.pattern_update.status != PostProcessingStatus.COMPLETED:
            if event_result and event_result.events_stored > 0:
                update_result = run_flow_3(conversation, event_result)
            else:
                update_result = skip_flow("no events extracted")
            update_conversation(conversation_id, "pattern_update", update_result)

        # Flow 4: Memory Update (ALWAYS runs)
        if post_conv.memory_update.status != PostProcessingStatus.COMPLETED:
            memory_result = run_flow_4(conversation, event_result)
            update_conversation(conversation_id, "memory_update", memory_result)

        # Workout summary (if workout session)
        if conversation.mode == ConversationMode.WORKOUT:
            generate_workout_summary(conversation, event_result)
```

### Checkpointing

Each flow updates `conversation.post_conversation.{flow_name}.status` to `COMPLETED` or `FAILED` after it runs. If the Lambda crashes mid-way:
- SQS redelivers the message
- Worker checks which flows already completed
- Resumes from the next incomplete flow
- Already-completed flows are skipped

---

## Flow 1: Event Extraction

### Step 1: Module Identification

**Purpose:** Identify which of the 17 modules have loggable events in the transcript.

**Context sent to LLM:**

1. **Transcript** — flattened, chronological, speaker-labeled:
   ```
   User: I had a protein shake after the workout
   AI: Nice, how was your sleep last night?
   User: Slept about 6 hours, woke up tired
   ```
   No timestamps needed for identification. Speaker labels included.

2. **Module list with descriptions and examples** — pulled dynamically from `registry.get_all()`. Each module provides a `description` property with examples. Format:
   ```
   - nutrition: Meals, food intake, calories, macros, snacks, drinks.
     Examples: "I had eggs for breakfast", "grabbed a protein shake", "ate pizza for dinner"
   - sleep: Sleep duration, quality, disruptions, naps.
     Examples: "slept 6 hours", "woke up at 3am", "took a nap"
   - training: Exercises, sets, reps, weights, cardio, duration.
     Examples: "did bench press 4x8 at 80kg", "ran 5km", "yoga session"
   ...
   ```

3. **Conversation mode** — "standard", "workout", or "onboarding"

4. **For workout mode:** workout state text appended with a note: "This is a workout session. The workout state summary below contains structured exercise data."

**NOT sent:** Full event schemas, user memories, pattern data, pre-conversation context.

**Prompt:**

```
You are part of a health and fitness tracking system. Given a conversation transcript,
identify which health modules contain loggable event data.

A module has loggable data if the user explicitly mentioned something that should be
recorded as a health event — not just a passing reference or question.

Rules:
- "I had eggs for breakfast" → nutrition (loggable: describes a meal)
- "How much protein should I eat?" → NOT nutrition (question, no data to log)
- "My shoulder has been hurting" → injury (loggable: reports an injury)
- "I slept terribly" → sleep (loggable: reports sleep quality)
- "What exercises should I do?" → NOT training (question, no data)

Only include modules where there is concrete data to extract and store.
```

**Response model:**

```python
class ModuleIdentificationLLMResponse(BaseModel):
    modules_with_events: list[ModuleMatch]
    no_events_found: bool

class ModuleMatch(BaseModel):
    module_name: str          # must be a valid ModuleName enum value
    relevant_snippet: str     # the part of transcript that contains the data
    estimated_event_count: int
```

**Post-LLM code validation:**
- Validate each `module_name` against `ModuleName` enum
- Remove duplicates
- If `no_events_found == true`, skip Step 2, mark Flow 1 as `SKIPPED`, proceed to Flow 4

---

### Step 2: Per-Module Event Extraction

**Purpose:** For each identified module, extract structured events from the transcript.

**Runs N times** — once per module identified in Step 1. Can be parallelized.

**Context sent to LLM:**

1. **Relevant transcript snippet** — from Step 1's `relevant_snippet` plus a few surrounding turns for context. NOT the full transcript.

2. **Module's LLM response schema** — the `{Module}EventLLMResponse` Pydantic model passed as `response_model` to `complete_structured()`. This is the extraction-only schema without system fields.

3. **Module description + examples** — same as Step 1 but only for this module.

4. **Conversation date + user timezone** — for setting `event_date`. "I had dinner last night" needs today's date to calculate.

5. **For workout mode + training module:** Send `workout_state_text` instead of transcript snippet. Prompt says: "Extract training events from this workout state summary."

6. **For workout mode + other modules:** Send transcript snippet as normal.

**NOT sent:** Other modules' schemas, pattern data, memory data, full transcript.

**Prompt:**

```
Extract all {module_name} events from this conversation. Return each event as a
structured object matching the schema provided.

Rules:
- If the user mentioned multiple events for this module (e.g., two meals), return
  multiple objects
- Set event_date based on what the user said relative to the conversation date
  ({conversation_date}, timezone: {timezone})
  - "I had breakfast this morning" → today's date, morning time
  - "Yesterday I went for a run" → yesterday's date
  - If no time specified, use the conversation timestamp
- Do not extract duplicate events — if the user mentioned the same thing twice,
  extract it once
- Only extract data the user explicitly stated — do not infer or estimate values
  they didn't mention
- For exercise names: use the most common gym name in title case
  (e.g., "Bench Press" not "flat bench press" or "barbell bench")
```

**Response model (per module):**

Each module has a `{Module}EventLLMResponse` in its `schema.py`. Example for nutrition:

```python
class NutritionEventLLMResponse(BaseModel):
    """LLM extraction schema for nutrition events. No system fields."""
    event_date: datetime
    meal_type: MealType = MealType.OTHER
    meal_time: Optional[str] = None
    meal_description: Optional[str] = None
    foods: list[FoodItem]
    total_calories: Optional[float] = None
    total_protein_g: Optional[float] = None
    total_carbs_g: Optional[float] = None
    total_fat_g: Optional[float] = None
    hunger_before: Optional[int] = None
    satiety_after: Optional[int] = None
    meal_context: Optional[MealContext] = None
    notes: Optional[str] = None
```

Example for training:

```python
class TrainingEventLLMResponse(BaseModel):
    """LLM extraction schema for training events."""
    event_date: datetime
    training_type: TrainingType
    training_name: Optional[str] = None
    exercise_name: str           # what the user said
    canonical_exercise: str      # normalized name
    description: Optional[str] = None
    duration_minutes: Optional[int] = None
    rpe: Optional[int] = None
    performance_quality: Optional[PerformanceQuality] = None
    strength_data: Optional[StrengthData] = None
    cardio_data: Optional[CardioData] = None
    notes: Optional[str] = None
```

Wrapper response:

```python
class EventExtractionLLMResponse(BaseModel):
    events: list[{Module}EventLLMResponse]
    extraction_notes: Optional[str] = None
```

**Post-LLM processing:**

For each extracted event:
1. Add system fields: `user_id`, `conversation_id`, `logged_via = EventSource.VOICE_CONVERSATION`, `created_at`, `updated_at`, `module`
2. **Dedup check:** Query DB for events with same `user_id`, `conversation_id`, module, and similar `event_date` (within 1 hour). If match found, skip.
3. Call `registry.get(module).create_service(repo).create(event_dict, user_id, source=VOICE_CONVERSATION)`
4. Collect returned `event_id`

**After all modules processed:**

Update conversation document:
```python
conversation.post_conversation.event_storage = EventStorageResult(
    status=PostProcessingStatus.COMPLETED,
    completed_at=now,
    events_extracted=total_extracted,
    events_stored=total_stored,
    event_ids=[...],
    modules_with_events=[...],
    errors=[...]
)
```

---

## Flow 2: Pattern Activation

**Purpose:** Check if newly extracted events trigger any pattern definitions. If yes, create tracking instances.

**Pre-LLM code filtering (heavy):**

```python
# 1. Get all activatable pattern definitions
patterns = pattern_repo.find({
    "user_id": user_id,
    "state": "active",                    # pattern DEFINITION is available
    "invalidation.invalidated": {"$ne": True}
})

# 2. Filter to patterns whose modules overlap with new events
new_event_modules = set(event_result.modules_with_events)
candidates = [p for p in patterns if set(p.modules_involved) & new_event_modules]

# 3. Remove patterns that already have a tracking instance
user_active = user_active_patterns_repo.get_by_user(user_id)
tracking_pattern_ids = {
    inst.pattern_id
    for inst in (user_active.active_patterns if user_active else [])
    if inst.status in ("tracking",)
}
candidates = [p for p in candidates if p.pattern_id not in tracking_pattern_ids]

# 4. If no candidates remain, skip LLM call
if not candidates:
    return skip_flow("no candidate patterns")
```

**Context sent to LLM:**

1. **Newly stored events (simplified):**
   ```
   - [nutrition] 2026-03-19 22:30: Dinner — pizza and beer, ~1200 calories
   - [training] 2026-03-19 18:00: Bench Press 4x8@80kg, Squats 3x10@60kg (RPE 8)
   - [caffeine] 2026-03-19 20:00: Coffee, double espresso
   ```

2. **Candidate pattern definitions:**
   ```
   Pattern: "late_dinner_poor_sleep_a1b2c3"
   Type: simple_direct
   Description: "Late dinners (after 9pm) tend to cause poor sleep quality"
   Trigger: "Dinner logged after 9pm"
   Expected outcome: "Sleep quality below baseline"
   Modules: nutrition, sleep

   Pattern: "caffeine_evening_insomnia_d4e5f6"
   Type: simple_direct
   Description: "Evening caffeine leads to difficulty falling asleep"
   Trigger: "Caffeine consumed after 6pm"
   Expected outcome: "Reported difficulty falling asleep or sleep onset >30min"
   Modules: caffeine, sleep
   ```

3. **Today's date + user timezone**

**NOT sent:** Pattern statistics, confidence, surfacing rules, user memories, raw transcript, patterns already being tracked, patterns whose modules don't match.

**Prompt:**

```
You are part of a health and fitness coaching system that discovers and tracks
behavioral patterns in users' lives. A pattern is a recurring relationship between
events — for example, late dinners leading to poor sleep, or high training volume
without recovery leading to decreased performance.

Patterns go through a lifecycle: they are first discovered from historical data,
then activated when we detect a trigger event happening in real-time, then tracked
over days to see if the expected outcome occurs. Your job is the activation step.

You are given a set of events that were just logged from a conversation, and a set
of candidate pattern definitions. For each pattern, evaluate whether the new events
satisfy the trigger condition.

What 'trigger met' means:
- For simple_direct: The trigger event occurred (e.g., 'dinner after 9pm' — check
  if a nutrition event has a late meal time)
- For multi_day_sequence: The first step in the sequence occurred (e.g., 'alcohol
  consumption' — check if an alcohol event was logged)
- For cyclical: The relevant phase or time period has begun
- For long_term_trend: A data point continues or reverses the trend

Be precise — match the trigger condition against the actual event data.
'Dinner at 8:30pm' does NOT trigger 'dinner after 9pm'.
Context matters: a light snack is not a dinner. A recovery walk is not a
high-intensity session.

If you are unsure whether the trigger condition is met, do NOT activate. It is
better to miss an activation than to create a false one.
```

**Response model:**

```python
class PatternActivationLLMResponse(BaseModel):
    activations: list[PatternTriggerMatch]

class PatternTriggerMatch(BaseModel):
    pattern_id: str
    triggered: bool
    triggering_event_ids: list[str]
    reasoning: str
```

**Post-LLM code handling:**

For each `triggered: true`:
1. Validate `pattern_id` exists in candidates
2. Create instance in UserActivePatterns:
   ```python
   instance = {
       "pattern_id": pattern_id,
       "pattern_object_id": pattern._id,
       "instance_id": f"{pattern_id}_{today_str}",
       "triggered_at": now,
       "triggering_events": triggering_event_ids,
       "status": "tracking",
       "daily_logs": [{
           "day_number": 1,
           "calendar_date": today,
           "relevant_event_ids": triggering_event_ids,
           "day_status": "on_track",
           "notes": reasoning
       }],
       "relevance_window": {
           "start_date": today,
           "end_date": today + pattern.relevance_days,
           "total_days": pattern.relevance_days,
           "current_day": 1
       },
       "outcome_status": "pending",
       "surfacing_history": [],
       "created_at": now,
       "last_updated": now,
       "expires_at": today + pattern.relevance_days + 2  # buffer
   }
   ```
3. Update `Pattern.statistics.times_detected += 1`, `last_detected = now`
4. Update conversation document with activation results

**Edge cases:**
- Zero candidates after filtering → skip, mark as `SKIPPED`
- Zero events from Flow 1 → skip entirely
- LLM call fails → mark as `FAILED`, continue to Flow 3

---

## Flow 3: Active Pattern Update

**Purpose:** Update all currently tracking pattern instances with data from today's conversation.

**Pre-LLM:**

```python
# Fetch all tracking instances
user_active = user_active_patterns_repo.get_by_user(user_id)
tracking_instances = [
    inst for inst in (user_active.active_patterns if user_active else [])
    if inst.status == "tracking"
]

if not tracking_instances:
    return skip_flow("no tracking instances")

# Fetch pattern definitions for each tracking instance
pattern_defs = {
    inst.pattern_id: pattern_repo.get_by_pattern_id(inst.pattern_id)
    for inst in tracking_instances
}
```

**Context sent to LLM:**

1. **Tracking instances with their pattern definitions:**
   ```
   Instance: "late_dinner_poor_sleep_a1b2c3_20260318"
   Pattern: "Late dinners → poor sleep"
   Type: simple_direct
   Triggered: 2026-03-18 (yesterday — user had dinner at 10pm)
   Current day: 2 of 3
   Daily logs so far:
     Day 1 (Mar 18): dinner at 10pm [on_track]
   Expected today: Sleep quality data — did they sleep poorly?
   ```

2. **Newly stored events (from Flow 1)** — simplified summaries, same as Flow 2.

3. **Conversation transcript** — needed to check if pattern was surfaced/discussed.

4. **Pre-conversation questions** — from `conversation.pre_conversation_context`. If a question about this pattern was asked, the LLM checks the user's answer.

5. **Today's date + user timezone**

**NOT sent:** Pattern statistics, confidence, other users' data, module memories.

**Prompt:**

```
You are tracking active behavioral patterns for a user. Each pattern instance below
is currently being monitored — it was triggered on a specific date and is being
tracked day-by-day to see if the expected sequence plays out and the outcome occurs.

Your job is to update each instance based on today's conversation and newly logged events:

1. Daily log update: Add today as a new entry in daily_logs. Record which events
   are relevant to this pattern, and set the day_status:
   - "on_track" — the expected step/outcome for today happened as predicted
   - "deviating" — something happened that diverges from the expected pattern
   - "unknown" — not enough information (user didn't log relevant data today)

2. Sequence progress (multi_day_sequence only): Check if the expected step for
   today occurred. If yes, mark it completed. If the user did something that
   breaks the chain, mark the instance as broken.

3. Surfacing check: Did this pattern come up in the conversation? Was it
   mentioned in the pre-conversation questions? If yes, record:
   - What was surfaced (the question or statement)
   - User's reaction ("acknowledged", "dismissed", "followed_guidance", "ignored")
   - Whether they followed any suggested guidance

4. Status change:
   - If the sequence is broken mid-way → change status to "broken" with a reason
   - Otherwise keep status as "tracking" — the nightly job handles completion
   - NEVER mark anything as "completed" — that is the nightly job's responsibility

If a tracking instance has nothing to do with today's events or conversation,
return it with updated=false and a note saying "no relevant data today".
```

**Response model:**

```python
class PatternUpdateLLMResponse(BaseModel):
    updates: list[InstanceUpdate]

class InstanceUpdate(BaseModel):
    instance_id: str
    updated: bool
    new_daily_log_entry: Optional[DailyLogEntry] = None
    sequence_step_completed: Optional[str] = None
    status_change: Optional[str] = None       # only "broken" or null
    broken_reason: Optional[str] = None
    surfacing: Optional[SurfacingEntry] = None
    update_reasoning: str

class DailyLogEntry(BaseModel):
    day_number: int
    calendar_date: str
    relevant_event_ids: list[str]
    day_status: str                           # "on_track", "deviating", "unknown"
    notes: Optional[str] = None

class SurfacingEntry(BaseModel):
    text_surfaced: str
    user_reaction: Optional[str] = None       # "acknowledged", "dismissed", "followed_guidance", "ignored"
    guidance_followed: Optional[bool] = None
```

**Post-LLM code handling:**

1. Validate instance_ids exist
2. For each updated instance:
   - Append new daily_log entry
   - Update sequence_progress if applicable
   - If `status_change == "broken"`: set `status: "broken"`, `completion_reason: "sequence_broken"`
   - Update surfacing_history
   - Set `last_updated = now`
3. Save UserActivePatterns document
4. Update conversation document

**Edge cases:**
- Zero tracking instances → skip, mark as `SKIPPED`
- No relevant events for any instance → still run (transcript might have surfacing data)
- Batching: if >10 instances, batch into groups of 10 per LLM call
- LLM fails → mark as `FAILED`, continue to Flow 4

**Key boundary:** Flow 3 NEVER marks anything `completed`. Only `broken` or keeps as `tracking`. The nightly job evaluates outcomes and handles completion.

---

## Flow 4: Memory Update

### Phase 1: Core Memory Update (VoiceAIMemory)

**Always runs** — even if Flow 1 extracted zero events.

**Context sent to LLM:**

1. **Full conversation transcript** — flattened, speaker-labeled. The LLM needs the entire conversation to catch any personal revelations.

2. **Current core memory:**
   - `user_profile` (age, location, occupation, fitness level, etc.)
   - `preferences` (dietary, training, sleep, communication)
   - `goals` (specific_goals, current_focus)
   - `recent_mentions` (active mentions)

   The LLM needs current state to know what's new vs already known.

3. **Conversation mode** — standard/workout/onboarding

4. **Events stored summary (from Flow 1)** — brief: "3 events stored: nutrition (1), training (1), sleep (1)". Helps LLM avoid duplicating event data as mentions.

**NOT sent:** Module memories, pattern data, full event documents, pre-conversation questions.

**Prompt:**

```
You are updating a user's long-term memory profile based on their conversation.
This memory persists across all future conversations and helps the system
personalize its interactions.

Extract updates from the transcript in these categories:

PROFILE UPDATES: New or changed personal information — age, location, occupation,
fitness level, training experience, body metrics. Only update if the user explicitly
stated something different from the current profile. Do not infer or guess.

PREFERENCE UPDATES: Dietary preferences, training preferences (time of day,
environment, style), sleep habits, communication style. Only update if the user
expressed a clear preference, not a one-time behavior. "I had salad today" is NOT
a dietary preference. "I've gone vegetarian" IS.

GOAL UPDATES:
- New goals: "I want to run a marathon", "trying to hit 100kg bench"
- Status changes: "I hit my bench target" → achieved, "not focusing on weight loss
  anymore" → abandoned
- Focus changes: add/remove from current focus areas

RECENT MENTIONS: Temporary, time-bound things worth remembering for a few weeks:
- Travel: "going to Goa next week"
- Experiments: "trying intermittent fasting this month"
- Life events: "exams coming up"
- Schedule changes: "working night shifts for 2 weeks"
- Injury updates: "shoulder feeling better"

Recent mentions expire after 30 days. If the user re-mentions something already
in recent_mentions, update the count and reset expiry — don't duplicate.

Rules:
- Do not update anything the user didn't explicitly say
- If current profile already has the information, skip it
- Preferences require pattern or explicit statement, not one-time behavior
- NEVER update template_status — that is exclusively managed by the nightly job
```

**Response model:**

```python
class CoreMemoryUpdateLLMResponse(BaseModel):
    profile_updates: list[FieldUpdate]
    preference_updates: list[FieldUpdate]
    goal_updates: GoalUpdates
    recent_mention_updates: MentionUpdates

class FieldUpdate(BaseModel):
    field_path: str                  # e.g., "user_profile.location"
    new_value: Any
    source_quote: str                # exact quote from transcript

class GoalUpdates(BaseModel):
    new_goals: list[NewGoal]
    status_changes: list[GoalStatusChange]
    focus_changes: list[FocusChange]

class NewGoal(BaseModel):
    module: str
    description: str
    target_value: Optional[str] = None
    target_date: Optional[str] = None

class GoalStatusChange(BaseModel):
    goal_description: str            # to match existing goal
    new_status: str                  # "achieved", "abandoned", "paused"
    reason: str

class FocusChange(BaseModel):
    action: str                      # "add" or "remove"
    focus_area: str

class MentionUpdates(BaseModel):
    new_mentions: list[NewMention]
    re_mentions: list[str]           # mention texts that already exist

class NewMention(BaseModel):
    mention: str
    category: str                    # "travel", "experiment", "life_event", "schedule_change", "injury_update", "other"
    related_module: Optional[str] = None
    actionable: bool
```

**Post-LLM code handling:**

1. Validate field paths exist in VoiceAIMemory schema
2. Profile updates: `$set` field_path to new_value
3. Preference updates: `$set` field_path to new_value
4. New goals: `$push` into `goals.specific_goals` with `status="active"`, `created_at=now`
5. Goal status changes: find matching goal, `$set` status
6. Focus changes: `$addToSet` or `$pull` on `goals.current_focus`
7. New mentions: `$push` with `expires_at = now + 30 days`, `status = "active"`, `mention_count = 1`
8. Re-mentions: find existing, `$inc mention_count`, `$set expires_at = now + 30 days`
9. Set `metadata.last_memory_update_run = now`

---

### Phase 2: Module Memory Updates

**Runs once per affected module.** Can be parallelized.

**Affected modules =** union of:
- Modules with events from Flow 1
- Modules mentioned in conversation (even without events)

Code identifies affected modules. If zero, skip Phase 2.

**Context sent to LLM (per module):**

1. **Current module memory** — `memory_notes` and key structured fields. NOT baselines or template_status.

2. **Events stored for this module (from Flow 1)** — if any.

3. **Relevant transcript snippet** — parts related to this module.

**NOT sent:** Baselines, template_status, other modules' data, pattern data.

**Prompt:**

```
You are updating the module-specific memory for the {module_name} module. This
memory stores important observations and notes about the user's behavior related
to this module.

Update memory_notes with new observations from this conversation. Memory notes
are key-value pairs that capture behavioral observations for future personalization.

Good memory notes examples:
- "preferred_protein_source": "Chicken and whey protein"
- "typical_dinner_time": "Usually eats between 8-9pm"
- "bench_press_plateau": "Stuck at 80kg for 3 weeks"
- "sleep_issue": "Consistently wakes at 3am, possibly stress-related"

Rules:
- Add notes for genuinely useful observations, not trivial data
- Update existing notes if new information refines them
- Remove notes that are no longer relevant
- Do NOT update template_status — EVER. Return template_status_updates
  as an empty array. This is managed exclusively by the nightly job.
- Structured field updates only when user explicitly states a change
```

**Response model:**

```python
class ModuleMemoryUpdateLLMResponse(BaseModel):
    memory_notes_updates: list[NoteUpdate]
    structured_field_updates: list[FieldUpdate]
    template_status_updates: list                # MUST ALWAYS BE EMPTY

class NoteUpdate(BaseModel):
    action: str                      # "add", "update", "remove"
    key: str
    value: Optional[str] = None      # null for "remove"
```

**Post-LLM code handling:**

1. **ENFORCE:** If `template_status_updates` is non-empty → force to `[]`, log warning
2. Note updates: `add`/`update` → `$set memory_notes.{key}`, `remove` → `$unset memory_notes.{key}`
3. Structured field updates: validate field path, `$set`
4. Set `updated_at = now`
5. Update conversation document with Phase 2 results

---

## Error Handling Strategy

| Scenario | Behavior |
|----------|----------|
| Flow 1 fails entirely | Mark as `FAILED`. Skip Flows 2-3. Still run Flow 4. |
| Flow 1 Step 1 LLM returns invalid JSON | Attempt to fix. If not fixable, mark as `FAILED`. |
| Flow 1 Step 2 fails for one module | Log error, continue with other modules. Partial success. |
| Flow 1 extracts zero events | Mark as `SKIPPED`. Skip Flows 2-3. Run Flow 4. |
| Flow 2 LLM fails | Mark as `FAILED`. Continue to Flow 3. |
| Flow 2 code pre-filter finds zero candidates | Mark as `SKIPPED`. Continue to Flow 3. |
| Flow 3 LLM fails | Mark as `FAILED`. Continue to Flow 4. |
| Flow 3 has zero tracking instances | Mark as `SKIPPED`. Continue to Flow 4. |
| Flow 4 Phase 1 fails | Log error, attempt Phase 2 anyway. |
| Flow 4 Phase 2 fails for one module | Log error, continue with other modules. |
| Flow 4 LLM attempts template_status update | Block it (force empty), log warning. |
| Database write fails | Log critical error, retry once. If still fails, mark flow as `FAILED`. |
| Lambda timeout approaching | Each flow checks remaining time. If <60s left, stop and mark remaining flows as `FAILED` with reason "timeout". |

**Flow 4 always runs** — regardless of what happened in Flows 1-3. Even a conversation with zero events can reveal preferences, goals, or mentions.

---

## File Structure

```
calorify/
├── workers/
│   ├── post_conversation_worker.py          # SQS handler, orchestrates all 4 flows
│   └── prompts/
│       └── post_conversation/
│           ├── module_identification.py      # Step 1 prompt builder
│           ├── event_extraction.py           # Step 2 prompt builder
│           ├── pattern_activation.py         # Flow 2 prompt builder
│           ├── pattern_update.py             # Flow 3 prompt builder
│           ├── core_memory_update.py         # Flow 4 Phase 1 prompt builder
│           └── module_memory_update.py       # Flow 4 Phase 2 prompt builder
├── pipeline/
│   ├── event_storage.py                     # Flow 1 implementation
│   ├── pattern_activation.py                # Flow 2 implementation
│   ├── pattern_update.py                    # Flow 3 implementation
│   └── memory_update.py                     # Flow 4 implementation
├── app/
│   ├── nutrition/schema.py                  # Add NutritionEventLLMResponse
│   ├── training/schema.py                   # Add TrainingEventLLMResponse
│   ├── sleep/schema.py                      # Add SleepEventLLMResponse
│   └── ... (all 17 modules)
├── core/
│   ├── base_module.py                       # Add llm_response_schema property
│   └── registry.py                          # Add get_all_descriptions()
```

---

## Workout Summary Generation

**When:** After Flow 1 completes, if `conversation.mode == ConversationMode.WORKOUT`.

**Generated by:** Code (deterministic), not LLM.

**Data source:** TrainingEvents extracted in Flow 1.

**Schema:**

```python
class WorkoutSummary(BaseModel):
    routine_name: Optional[str]
    workout_date: datetime
    duration_minutes: float
    workout_mode: str
    exercises: list[ExerciseSummary]
    total_sets: int
    total_reps: int
    total_volume_kg: float
    total_exercises: int
    exercises_completed: int
    exercises_skipped: int
    comparison: Optional[WorkoutComparison] = None
    generated_at: datetime

class ExerciseSummary(BaseModel):
    exercise_name: str
    canonical_exercise: str
    sets: list[SetSummary]
    status: str                    # "completed", "partial", "skipped"
    is_planned: bool
    notes: Optional[str] = None

class SetSummary(BaseModel):
    set_number: int
    reps: Optional[int] = None
    weight: Optional[str] = None
    duration_seconds: Optional[float] = None
    rpe: Optional[float] = None

class WorkoutComparison(BaseModel):
    previous_date: datetime
    volume_change_pct: float
    exercises_in_common: int
    notable_changes: list[str]
```

**Stored in:** `conversation.workout_summary`

**Comparison logic:** Query for the last Conversation with the same `routine_name` for this user. Calculate volume difference, rep differences, notable changes. All code — no LLM.

---

## LLM Response Models — Where They Live

Each module's `schema.py` gets a new class:

```python
# In calorify/app/nutrition/schema.py (alongside NutritionEvent)

class NutritionEventLLMResponse(BaseModel):
    """LLM extraction response schema — data fields only, no system fields."""
    event_date: datetime
    meal_type: MealType = MealType.OTHER
    meal_time: Optional[str] = None
    ...
```

`BaseModule` gets a new property:

```python
# In calorify/core/base_module.py

@property
def llm_response_schema(self) -> Optional[Type[BaseModel]]:
    """Pydantic model for LLM structured output. Override in module."""
    return None
```

`ModuleRegistry` gets a new method:

```python
# In calorify/core/registry.py

def get_all_descriptions(self) -> dict[str, str]:
    """Return {module_name: description_with_examples} for prompt building."""
    return {m.name.value: m.description for m in self._modules.values()}
```

---

## Summary: Total LLM Calls Per Conversation

| Flow | Calls | Model |
|------|-------|-------|
| Flow 1 Step 1 | 1 (module identification) | GPT-5 |
| Flow 1 Step 2 | N (one per identified module, parallelizable) | GPT-5 |
| Flow 2 | 0 or 1 (skip if no candidates) | GPT-5 |
| Flow 3 | 0 or 1 (skip if no tracking instances) | GPT-5 |
| Flow 4 Phase 1 | 1 (core memory, always runs) | GPT-5 |
| Flow 4 Phase 2 | M (one per affected module, parallelizable) | GPT-5 |

**Typical conversation:** 1 + 2 + 1 + 0 + 1 + 2 = **7 LLM calls**
**Minimal conversation (no events):** 1 + 0 + 0 + 0 + 1 + 0 = **2 LLM calls**
**Heavy conversation (5 modules):** 1 + 5 + 1 + 1 + 1 + 5 = **14 LLM calls**

At GPT-5 pricing and typical token counts, estimated cost: $0.05-0.30 per conversation.
