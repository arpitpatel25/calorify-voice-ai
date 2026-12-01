# Timer System Design

This document is the implementation contract for the timer system. It is the
single source of truth for the design — anything ambiguous here is a bug
in this doc, not the implementer's call.

> **Builds on:** `docs/EVENT_BASED_ARCHITECTURE.md`. The wire envelope,
> UI vs infra category split, and the `UIEventEmitter` component must be
> in place before this PR begins. Rest-timer events
> (`timer.rest_started/warning/done/cancelled`) already exist as part of
> that PR. This PR adds activity timers and auto-rest.

---

## Why This Exists

### What's missing today

After the event-based architecture PR, the backend can already:

- Send `timer.rest_started/warning/done/cancelled` UI events when a rest
  timer is explicitly requested by an LLM tool call
- Render those events live on Flutter without any TTS audio
- Fire `set.logged` and `exercise.changed` UI events from state diffs

What's still missing for real workout UX:

1. **Active / activity timers.** No way to time "the user is currently
   doing a plank." The user has to mentally track the duration or rely on
   their watch. Same problem for any duration-based activity: wall sit,
   dead hang, farmer's carry, isometric holds, hold-style stretches,
   and broader cases like a treadmill walk where the user wants to know
   total elapsed time.
2. **Auto-rest preference.** Today, every rest timer requires the LLM to
   call `start_timer` explicitly. A user doing a normal lifting session
   has to either ask for the timer every set or do without. Most lifters
   want a fixed rest interval (60s / 90s / 2min) and want it to fire
   automatically.
3. **Per-turn override of auto-rest.** Drop sets, supersets, and rest-pause
   protocols all need "no rest this time, going again" behavior without
   disabling the global preference.

### Audience this is for

The product targets the full athletic spectrum, not just lifters:

- Strength / hypertrophy lifters → rest between sets
- Yoga / mobility / static holds → activity timer for the hold
- D1 athletes doing drills → activity timer per drill
- Endurance athletes doing a treadmill walk / run → activity timer for
  the whole session
- CrossFit / HIIT (cyclic timers — boxing rounds, EMOM, AMRAP, Tabata)
  → **deferred** to a future PR; the architecture must not preclude them

Everything in this PR is a non-cyclic timer. Cyclic / multi-phase timers
are an explicit follow-up.

---

## Scope (locked)

### In this PR

1. **Activity timers** — single-segment stopwatch, started by the LLM when
   the user begins a duration-based activity, stopped on transition or
   on explicit "done." Live counter on Flutter, AI announces total
   duration on stop in both ambient and assist modes.
2. **Auto-rest preference** — session-wide single integer. User sets it
   once ("rest 90 seconds between sets"), it fires after every successful
   set log unless overridden for that turn.
3. **Per-turn auto-rest override** — `skip_auto_rest_this_time` flag.
   User says "going again" / "no rest" / "drop set" → state updater
   detects → engine doesn't fire the rest timer for that turn only.
4. **Disable auto-rest** — sentinel value `auto_rest_seconds = 0`.
   Triggered by phrases like "stop auto rest" / "no auto rest".
5. **Concurrent timers** — rest timer and activity timer can run
   simultaneously. They are independent — different events, different
   IDs, different UI. Backend does not coordinate them.
6. **Removal of legacy stopwatch tools** — `start_stopwatch` and
   `stop_stopwatch` tools (in `calorify/voice/tools/workout/`) are
   removed. Their use cases are subsumed by the LLM-driven activity
   timer path.

### Explicitly NOT in this PR

- Cyclic timers: boxing rounds, EMOM, Tabata, AMRAP, "for time" countdowns.
- Multi-segment activity timers (e.g., live split announcement when a
  treadmill walker changes pace mid-walk). Pace splits surface in the
  post-session summary instead.
- Per-exercise rest preferences ("90s for bench, 2min for squats"). One
  global value per session.
- Pace targets, coach prompts, lap auto-detection, GPS-based features.
- Persistence of `auto_rest_seconds` across sessions (write to user doc).
  v1 is session-only; user re-states preference each session.
- Post-session analytics on timer data (rest gaps, exercise totals,
  pace breakdowns). Belongs in the post-conversation pipeline as a
  separate PR.
- Pre-emptive activity timer for non-duration exercises (bench press,
  squats, etc.). The activity timer fires only when the LLM marks the
  utterance as starting a duration-based activity.

---

## Architecture

### Where each concern lives

```
User utterance
   ↓
TurnDetector → TurnCompleteEvent
   ↓
WorkoutEngine._process_utterance()
   ↓
TurnClassifier (silent_log / needs_llm / ignore)  [unchanged]
   ↓
WorkoutStateUpdater (Pydantic structured output)  ← ADDS new fields
   ↓
WorkoutEngine._handle_silent_log_v3()  ← reads new fields, fires events
   ├─ if start_activity_timer: publish ActivityTimerStartedEvent
   ├─ if stop_activity_timer: publish ActivityTimerStoppedEvent + speak duration
   ├─ if auto_rest_seconds set/changed: update WorkoutState.auto_rest_seconds
   └─ if set logged AND auto_rest_seconds > 0 AND NOT skip_auto_rest_this_time:
         publish ToolResultEvent(start_timer, seconds=N)
         (TimerServiceComponent picks it up — same path as today)
   ↓
UIEventEmitter (existing) → JSON UI event on WebSocket
```

### Why this shape

- **Activity timer detection sits in the LLM, not in code.** The state
  updater LLM is already running on every silent_log turn; adding output
  fields is free. Code reads typed fields and fires deterministically.
  No NLP in code, no exercise-name regex matching, no maintenance burden
  of a hardcoded duration-exercise list.
- **Auto-rest fires from the engine, not from the LLM.** Once the
  preference is set, every set log triggers the rest timer mechanically.
  The LLM's only job there is the per-turn `skip_auto_rest_this_time`
  flag for drop sets / supersets.
- **Reuses existing infrastructure.** `TimerServiceComponent` already
  exists and handles `start_timer` tool results. Auto-rest just publishes
  the same `ToolResultEvent` the LLM would have published explicitly,
  reusing the rest-timer event path that already ships UI events. No
  duplicate code.
- **New activity-timer path adds two events** (started, stopped) and one
  state field. The pattern is identical to the existing rest timer path —
  symmetric, easy to review.

---

## Schema Changes

### 1. `WorkoutStateUpdate` (Pydantic structured output)

**File:** `calorify/voice/workout/state_updater.py` (line ~96).

Add four fields to the existing class:

```python
class WorkoutStateUpdate(BaseModel):
    # Existing fields — unchanged
    current_exercise: Optional[str] = Field(None, ...)
    finished: Optional[str] = Field(None, ...)
    pending: Optional[str] = Field(None, ...)
    reason: str = Field("", ...)

    # NEW — activity timer
    start_activity_timer: bool = Field(
        False,
        description=(
            "True if the user has begun a duration-based activity that "
            "should be timed live. Examples: plank, wall sit, dead hang, "
            "farmer's carry, isometric holds, static stretches, treadmill "
            "walk, drills with a hold or duration component. False for "
            "non-duration exercises (bench press, squats, deadlifts, etc. "
            "where reps/weight is the metric)."
        ),
    )
    activity_timer_name: Optional[str] = Field(
        None,
        description=(
            "Display name for the activity being timed, in title case. "
            "Required when start_activity_timer=true. Examples: 'Plank', "
            "'Wall Sit', 'Treadmill Walk', 'Hollow Hold'."
        ),
    )
    stop_activity_timer: bool = Field(
        False,
        description=(
            "True if the user has indicated the active activity timer "
            "should stop (said 'done', 'finished', or transitioned to a "
            "different exercise). False otherwise."
        ),
    )

    # NEW — auto-rest preference
    auto_rest_seconds: Optional[int] = Field(
        None,
        description=(
            "Auto-rest preference in seconds. Set when the user states a "
            "rest interval ('rest 90 seconds between sets', 'make it 2 "
            "minutes'). Set to 0 to disable ('no auto rest', 'stop auto "
            "rest'). Leave None if the user did not mention rest "
            "preferences this turn."
        ),
    )
    skip_auto_rest_this_time: bool = Field(
        False,
        description=(
            "True if the user signaled they are NOT going to rest after "
            "this set ('going again', 'no rest', 'drop set', 'rest pause'). "
            "Only meaningful in the same turn that logged a set. Does NOT "
            "change the global auto_rest_seconds preference."
        ),
    )
```

### 2. `WorkoutState` (Mongo / engine state)

**File:** `calorify/app/conversation/schema.py` (line ~278).

```python
class ActivityTimerState(BaseModel):
    """State of an active activity (stopwatch) timer.

    Replaces the old StopwatchState. Adds activity_id (for UI event
    correlation) and activity_name (for the end-of-activity announcement).
    """

    activity_id: str           # short unique id, e.g. "act_4f3a"
    activity_name: str         # title-case display name, e.g. "Plank"
    started_at: datetime = Field(default_factory=_utcnow)


class WorkoutState(BaseModel):
    # ... existing fields ...
    active_timer: Optional[TimerState] = None              # rest countdown — unchanged
    active_activity_timer: Optional[ActivityTimerState] = None  # NEW — replaces active_stopwatch
    auto_rest_seconds: Optional[int] = None                # NEW — session preference

    # REMOVED: active_stopwatch (StopwatchState) — superseded by active_activity_timer
```

`StopwatchState` itself can be deleted from `schema.py` once
`active_stopwatch` references are removed (no other consumers in the
codebase).

### 3. New internal pipeline events

**File:** `calorify/voice/pipeline/core/events.py`.

```python
class EventType(Enum):
    # ... existing ...
    ACTIVITY_TIMER_STARTED = auto()
    ACTIVITY_TIMER_STOPPED = auto()


@dataclass
class ActivityTimerStartedEvent(Event):
    """An activity (stopwatch) timer was started for a duration-based exercise."""

    type: EventType = field(default=EventType.ACTIVITY_TIMER_STARTED, init=False)
    activity_id: str = ""
    activity_name: str = ""
    started_at_iso: str = ""   # ISO 8601 timestamp string for the wire


@dataclass
class ActivityTimerStoppedEvent(Event):
    """An activity timer was stopped — duration is computed."""

    type: EventType = field(default=EventType.ACTIVITY_TIMER_STOPPED, init=False)
    activity_id: str = ""
    activity_name: str = ""
    duration_seconds: int = 0
```

---

## Wire Contract (UI events)

Two new events; everything else (`timer.rest_*`) already exists from the
event-based PR.

| Event | Payload | When | Speech (ambient) | Speech (assist) |
|---|---|---|---|---|
| `timer.activity_started` | `{ activity_id, activity_name, started_at }` | LLM marks the utterance as starting a duration activity | silent (UI counter is enough) | silent |
| `timer.activity_stopped` | `{ activity_id, activity_name, duration_seconds }` | LLM marks `stop_activity_timer=true`, OR engine auto-stops on transition | **speak** "{activity_name}: {duration}." | **speak** "{activity_name}: {duration}." |

`activity_id` is a short backend-assigned string (`act_<hex>`). Flutter
uses it to associate started → stopped if multiple activity timers occur
in a session.

`duration_seconds` is computed by the engine as
`now - active_activity_timer.started_at`, rounded to nearest second.

`started_at` in the started event is the ISO 8601 server timestamp,
used by Flutter to render a smooth counter that's anchored to the
backend clock (Flutter ticks locally between events).

### Speech format for activity_stopped

For `duration_seconds < 60`: `"<Name>: <N> seconds."`
For `60 ≤ duration_seconds < 3600`: `"<Name>: <minutes> minute(s) <seconds> seconds."` —
omit the seconds part if the duration is a whole minute.
Example outputs:
- `"Plank: 42 seconds."`
- `"Treadmill walk: 12 minutes 30 seconds."`
- `"Wall sit: 2 minutes."`

The format helper lives in `UIEventEmitter` (see file changes below).

---

## Engine Logic

**File:** `calorify/voice/workout/engine.py`,
inside `_handle_silent_log_v3()` (line ~370).

After the existing state-diff + `WorkoutStateChangedEvent` publication,
add:

```python
# 1. Auto-rest preference: update if the LLM set a value.
if update.auto_rest_seconds is not None:
    if update.auto_rest_seconds > 0:
        self._workout_state.auto_rest_seconds = update.auto_rest_seconds
        logger.info(
            "[ENGINE] auto_rest_seconds set to %d", update.auto_rest_seconds,
        )
    elif update.auto_rest_seconds == 0:
        self._workout_state.auto_rest_seconds = None
        logger.info("[ENGINE] auto_rest_seconds disabled")

# 2. Activity timer start
if update.start_activity_timer and update.activity_timer_name:
    # Auto-stop any active timer first (belt-and-suspenders if the LLM
    # forgot to set stop_activity_timer on transition).
    if self._workout_state.active_activity_timer is not None:
        await self._stop_activity_timer(reason="superseded")

    activity_id = f"act_{secrets.token_hex(4)}"
    started_at = datetime.now(timezone.utc)
    self._workout_state.active_activity_timer = ActivityTimerState(
        activity_id=activity_id,
        activity_name=update.activity_timer_name,
        started_at=started_at,
    )
    await self._bus.publish(ActivityTimerStartedEvent(
        activity_id=activity_id,
        activity_name=update.activity_timer_name,
        started_at_iso=started_at.isoformat(),
    ))

# 3. Activity timer stop (LLM-driven OR engine-detected on exercise change)
should_stop_activity = (
    update.stop_activity_timer
    or (
        # Defensive: current exercise just changed AND there's an active
        # activity timer for the OLD exercise → auto-stop even if LLM
        # forgot to set the flag.
        exercise_changed
        and self._workout_state.active_activity_timer is not None
    )
)
if should_stop_activity and self._workout_state.active_activity_timer is not None:
    await self._stop_activity_timer(reason="user_done" if update.stop_activity_timer else "transition")

# 4. Auto-rest fire (after a successful set log)
if (
    set_logged_event_exercise is not None
    and self._workout_state.auto_rest_seconds
    and not update.skip_auto_rest_this_time
):
    await self._bus.publish(ToolResultEvent(
        tool_name="start_timer",
        tool_call_id="auto_rest",
        result={"seconds": self._workout_state.auto_rest_seconds},
        is_error=False,
    ))
    logger.info(
        "[ENGINE] auto-rest fired: %ds",
        self._workout_state.auto_rest_seconds,
    )
elif (
    set_logged_event_exercise is not None
    and update.skip_auto_rest_this_time
):
    logger.info("[ENGINE] auto-rest skipped this turn (drop set / continuation)")
```

Helper method:

```python
async def _stop_activity_timer(self, *, reason: str) -> None:
    """Stop the active activity timer, publish the stopped event, clear state."""
    timer = self._workout_state.active_activity_timer
    if timer is None:
        return
    duration = max(0, int(
        (datetime.now(timezone.utc) - timer.started_at).total_seconds()
    ))
    await self._bus.publish(ActivityTimerStoppedEvent(
        activity_id=timer.activity_id,
        activity_name=timer.activity_name,
        duration_seconds=duration,
    ))
    self._workout_state.active_activity_timer = None
    logger.info(
        "[ENGINE] activity timer stopped: %s = %ds (reason=%s)",
        timer.activity_name, duration, reason,
    )
```

### Resume / hibernate behavior

If a session resumes (existing flow in `ws_server.py`), the
`active_activity_timer` field is restored from the workout document.
Flutter renders the counter starting from the restored `started_at`.
If the gap is too large (e.g., > 30 minutes — meaning the user hibernated
mid-plank), the engine should auto-stop the timer on resume rather than
report a 30-minute plank. Implementation: in `WorkoutEngine.resume_session()`,
check `now - active_activity_timer.started_at`; if > 30 minutes, call
`_stop_activity_timer(reason="resume_stale")` before reconnecting the WS.

---

## UIEventEmitter changes

**File:** `calorify/voice/pipeline/components/ui_event_emitter.py`.

Subscribe to two new internal events and forward as UI events. Add to
`start()`:

```python
self.bus.subscribe(EventType.ACTIVITY_TIMER_STARTED, self._on_activity_started)
self.bus.subscribe(EventType.ACTIVITY_TIMER_STOPPED, self._on_activity_stopped)
```

Handlers:

```python
async def _on_activity_started(self, event: ActivityTimerStartedEvent) -> None:
    await self._emit(
        "timer.activity_started",
        {
            "activity_id": event.activity_id,
            "activity_name": event.activity_name,
            "started_at": event.started_at_iso,
        },
        speak_skip=True,  # silent on start; UI counter is enough
    )

async def _on_activity_stopped(self, event: ActivityTimerStoppedEvent) -> None:
    payload = {
        "activity_id": event.activity_id,
        "activity_name": event.activity_name,
        "duration_seconds": event.duration_seconds,
    }
    spoken = self._format_activity_duration(event.activity_name, event.duration_seconds)
    await self._emit("timer.activity_stopped", payload, speak_skip=True)
    if self._speak_fn and spoken:
        await self._speak_fn(spoken)

@staticmethod
def _format_activity_duration(name: str, seconds: int) -> str:
    if seconds < 60:
        return f"{name}: {seconds} seconds."
    minutes = seconds // 60
    rem = seconds % 60
    if rem == 0:
        return f"{name}: {minutes} minute{'s' if minutes != 1 else ''}."
    return f"{name}: {minutes} minute{'s' if minutes != 1 else ''} {rem} seconds."
```

`speak_skip=True` for both events because speech is owned by the
emitter directly (custom format), not by the speech-table dispatch.
This keeps the table simpler.

---

## State Updater Prompt Additions

**File:** `calorify/voice/workout/state_updater.py`, in the
`SYSTEM_PROMPT` block (line ~26).

Append a new section to the prompt:

```
ACTIVITY TIMER & AUTO-REST RULES:

1. Set start_activity_timer=true when the user begins a duration-based
   activity. Always set activity_timer_name to the title-cased name.
   Examples that should fire it:
   - "starting plank" / "going to hold a wall sit"
   - "starting my treadmill walk"
   - "30 second hollow hold"
   - "I'm going to hang for as long as I can"
   - "starting agility ladder drill"

   Examples that should NOT fire it (non-duration):
   - "starting bench press" / "first set of squats"
   - "starting back squats — 3 sets of 8"

2. Set stop_activity_timer=true when the user signals the activity is
   over: "done", "finished", "stopping", "ok that's it for the plank".
   Also true if the user starts a different exercise (the engine will
   auto-stop as a safety net, but mark the flag if you can detect it).

3. Set auto_rest_seconds when the user states a rest preference:
   - "rest 90 seconds between sets" → 90
   - "two minute rest" / "give me 120 between sets" → 120
   - "set my rest to one minute" → 60
   Set to 0 to disable: "no auto rest", "stop the rest timer thing",
   "don't time my rest". Leave as null if the user did not mention rest.

4. Set skip_auto_rest_this_time=true when the user signals they are
   continuing immediately after this set:
   - "set done, going again"
   - "drop set" / "rest-pause"
   - "no rest, next one now"
   This does NOT change the global auto_rest_seconds — it just suppresses
   the timer for this single turn.
```

---

## Removals

These are deleted from the codebase as part of this PR (already
unreferenced after the changes above):

| File / symbol | Why |
|---|---|
| `calorify/voice/tools/workout/start_stopwatch.py` | Superseded by activity timer |
| `calorify/voice/tools/workout/stop_stopwatch.py` | Superseded by activity timer |
| `start_stopwatch` / `stop_stopwatch` registrations in `calorify/voice/tools/executor.py` | No longer registered |
| `start_stopwatch` / `stop_stopwatch` in `_WORKOUT_AMBIENT_TOOLS` (`executor.py`) | Tools no longer available to the LLM |
| `start_stopwatch` / `stop_stopwatch` tool definitions in `calorify/voice/session.py` (`get_tool_definitions`) | Tools not exposed to the LLM |
| `StopwatchState` class in `calorify/app/conversation/schema.py` | Replaced by `ActivityTimerState` |
| `WorkoutState.active_stopwatch` field | Replaced by `WorkoutState.active_activity_timer` |
| Engine `_execute_actions` branches for `START_STOPWATCH` / `STOP_STOPWATCH` (`engine.py`) | Action types no longer used |
| `ServiceActionType.START_STOPWATCH` / `STOP_STOPWATCH` enum values | If no remaining consumers |
| Tests covering the removed tools (`test_workout_tools.py`, `test_executor.py`) | Tests deleted alongside their code |

---

## Prompt Updates (other files)

**File:** `calorify/voice/prompts.py`.

Find references to "start_stopwatch" / "stop_stopwatch" / "start_timer"
in the `LAYER_2_WORKOUT_AMBIENT` and `LAYER_2_WORKOUT_ASSIST_AMBIENT`
sections and replace with descriptions of the new behavior:

- Remove "User asks for timing → call start_stopwatch or stop_stopwatch."
  Replace with a note that activity timers are handled automatically when
  the user names a duration-based activity.
- Update the timer guidance: "User asks for a timer → call start_timer."
  remains unchanged (rest timers still go through `start_timer`).
- Add: "If the user has set an auto-rest preference, the rest timer
  fires automatically after each logged set; don't call start_timer
  yourself for rest unless they ask for an explicit one-off."

Exact wording is left to the implementer — the constraints are: no LLM
should ever try to call `start_stopwatch` (it doesn't exist anymore), and
the LLM should know auto-rest exists so it doesn't redundantly call
`start_timer` after every set.

---

## File-by-File Change Map

| File | Change |
|---|---|
| `calorify/voice/workout/state_updater.py` | Add 5 fields to `WorkoutStateUpdate`; expand `SYSTEM_PROMPT` with new rules section |
| `calorify/app/conversation/schema.py` | Add `ActivityTimerState`; add `WorkoutState.active_activity_timer` and `auto_rest_seconds`; remove `StopwatchState` and `active_stopwatch` |
| `calorify/voice/pipeline/core/events.py` | Add `ACTIVITY_TIMER_STARTED` and `ACTIVITY_TIMER_STOPPED` enum values; add `ActivityTimerStartedEvent` and `ActivityTimerStoppedEvent` dataclasses |
| `calorify/voice/workout/engine.py` | Read 5 new structured-output fields; publish activity timer events; fire auto-rest after set log; add `_stop_activity_timer()` helper; auto-stop stale timer on resume; remove `_execute_actions` branches for `START_STOPWATCH` / `STOP_STOPWATCH` |
| `calorify/voice/pipeline/components/ui_event_emitter.py` | Subscribe to two new events; forward as `timer.activity_started` / `timer.activity_stopped`; format duration speech |
| `calorify/voice/session.py` | Remove `start_stopwatch` and `stop_stopwatch` tool definitions |
| `calorify/voice/tools/executor.py` | Remove tool registrations and ambient frozenset entries |
| `calorify/voice/tools/workout/start_stopwatch.py` | Delete file |
| `calorify/voice/tools/workout/stop_stopwatch.py` | Delete file |
| `calorify/voice/prompts.py` | Update workout-mode layers to remove stopwatch-tool references and mention auto-rest |
| `calorify/voice/pipeline/tests/test_ui_event_emitter.py` | Add tests for `activity_started` / `activity_stopped` event mapping |
| `calorify/voice/workout/tests/test_engine_timer.py` (new) | Engine-level tests: auto-rest fire / skip / disable, activity start / stop / auto-stop on transition, stale-timer resume |
| `calorify/voice/tools/tests/test_executor.py` | Remove tests for stopwatch tools; update `_WORKOUT_AMBIENT_TOOLS` count assertion |
| `calorify/voice/tools/tests/test_workout_tools.py` | Remove `TestStartStopwatch` / `TestStopStopwatch` test classes |

---

## Edge Cases Handled

| Edge case | Behavior |
|---|---|
| User logs set + says "going again" in same utterance | LLM sets `skip_auto_rest_this_time=true` → no rest fires this turn |
| User changes rest preference mid-set ("make it 60 seconds") | LLM sets `auto_rest_seconds=60` → next set log fires 60s, not the previous value |
| User says "no auto rest" | LLM sets `auto_rest_seconds=0` → engine clears state.auto_rest_seconds; future sets do not auto-fire |
| User starts plank, then starts bench press without saying "done" | Engine detects exercise change, auto-stops the activity timer. AI announces "Plank: <duration>." then continues with the new exercise |
| User starts plank during an active rest countdown | Both timers run concurrently. Flutter renders both. No backend coordination |
| User does a drop set immediately after a normal set | Set 1: rest fires. Set 2 of drop set: LLM detects "drop set" / "no rest" → `skip_auto_rest_this_time=true` → no rest |
| LLM forgets to set `start_activity_timer` on plank | No live timer. User can ask "how long has it been?" → `needs_llm` answers from timestamps. Acceptable v1 — observe and add fallback list if rate is high |
| LLM forgets to set `stop_activity_timer` on transition | Engine's defensive auto-stop fires when `current_exercise` changes |
| User hibernates mid-plank for 30+ minutes | On resume, engine sees stale activity timer → auto-stops with reason `resume_stale`; no inflated duration |
| Auto-rest fires but user's WS is hibernated | Timer runs; events are dropped at the WS layer (existing pattern). On resume, no replay — fine, the user knows they're past rest |

---

## Test Plan

### Unit (UIEventEmitter)

- `timer.activity_started` payload shape and silent emission (no speech)
- `timer.activity_stopped` payload shape and speech format
  - `< 60s` → "X seconds."
  - `60s, 90s, 120s` (boundary) → "1 minute.", "1 minute 30 seconds.", "2 minutes."
  - `multi-minute with seconds` → "12 minutes 30 seconds."

### Engine integration (mocked state updater)

- Auto-rest fires after set log when preference set
- Auto-rest does NOT fire when `skip_auto_rest_this_time=true`
- Auto-rest does NOT fire when `auto_rest_seconds == 0` (disabled)
- Auto-rest fires correct duration when preference is changed mid-session
- Activity timer start publishes `ActivityTimerStartedEvent` and updates state
- Activity timer stop publishes `ActivityTimerStoppedEvent` with correct duration
- Activity timer auto-stops when `current_exercise` changes even without
  explicit `stop_activity_timer` flag
- Activity timer auto-stops with `reason="superseded"` if a new
  `start_activity_timer` arrives while one is already active
- Activity timer auto-stops on resume if elapsed > 30 minutes

### Removal verification

- `_WORKOUT_AMBIENT_TOOLS` count assertion updated; `start_stopwatch` /
  `stop_stopwatch` not in the set
- Importing the deleted tool files raises `ImportError` (sanity check)
- Tool registry does not contain stopwatch tool names

---

## What "Done" Looks Like

- All edits in the file map applied; tests pass.
- Manual smoke test:
  1. Connect to `/ws/voice`. Set `auto_rest_seconds=90` via voice.
  2. Log a set → see `set.logged` then `timer.rest_started` (90s).
  3. Within 5s, log another set with "going again" → see `set.logged`, NO new rest timer.
  4. Say "starting plank" → see `timer.activity_started` with name="Plank".
  5. Wait 10 seconds; say "done" → see `timer.activity_stopped`,
     duration ≈ 10. AI speaks "Plank: 10 seconds."
  6. Disable: "no auto rest" → next set log fires no timer.
  7. End workout. Verify post-conversation pipeline still runs and
     timer-related state lands in the workout document.
- Ambient and assist mode both pass the smoke test.
- `docs/EVENT_BASED_ARCHITECTURE.md` (the parent doc) does NOT need
  changes — this PR adds events to the existing channel, doesn't change
  the wire format.
- This doc remains the authoritative spec; no decision drift during
  implementation. If the implementer needs to deviate, they update this
  doc first.
