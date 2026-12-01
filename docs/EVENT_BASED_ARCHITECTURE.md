# Event-Based Workout Communication Architecture

## Why This Exists

### The Problem

The current backend-to-frontend communication sends workout-mode acknowledgments (beeps, exercise transitions, timer alerts) through the **TTS audio pipe**. A short beep is generated as PCM, wrapped in a fake `TTSChunkEvent`, and streamed as a binary frame. This causes three problems:

1. **iOS audio mode crashes.** Every audio frame triggers `setAudioMode(ai_speaking)` on iOS. When a 150 ms beep finishes, Flutter calls `setAudioMode(listening)`. If a real AI response arrives before that call returns (~1.3 s on Bluetooth), two overlapping `setAudioMode` calls confuse iOS and it fires `interruptionBegan`, killing the audio session. Common in workout mode where ack-beeps are followed by real responses within seconds.

2. **Unnecessary latency.** A beep ack does a full server round trip — classifier → silent_log → generate beep PCM → stream over WebSocket → Flutter decodes and plays. For a sound that could play locally in <10 ms.

3. **No structured UI feedback.** Flutter has no way to know "an exercise was logged" vs "the AI wants to talk." Everything is audio. There's no event telling Flutter to show a timer countdown or an exercise transition card.

### The Solution

Workout mode keeps using two streams on the existing WebSocket, but **shifts everything that's not real conversation to JSON events**:

- **Audio (binary frames):** AI voice responses only. Used in pre-workout Q&A, standard mode, and `needs_llm` workout-mode responses where the AI actually speaks to the user.
- **JSON events:** structured events for everything else — exercise transitions, timer lifecycle, workout start/end, errors. Flutter dispatches by event type, updates UI, optionally plays a local sound.

This applies to **workout mode only**. Pre-workout and standard mode remain unchanged — the AI is having a real conversation there, no need for events.

### What This Document Is

The contract. Every decision needed to implement the change, in one place. If a decision is missing here, ask before coding.

---

## Wire Format

The WebSocket carries **two parallel streams**:

1. **JSON events** sent via `websocket.send_text(json.dumps(...))`. Every JSON frame is wrapped in the envelope below. This is the protocol surface for everything that isn't audio: workout state changes, timers, transcripts, lifecycle events, errors.
2. **Binary audio frames** sent via `websocket.send_bytes(...)`. These are TTS PCM chunks (the AI's voice). They are **not** enveloped — they're raw bytes to be played as-is by the client.

The two streams share a single WebSocket but have no shared schema. Clients distinguish them by frame type (`websocket.receive()` exposes `text` vs `bytes`).

```json
{
  "category": "ui" | "infra",
  "type": "<event_type_string>",
  "payload": { ... }
}
```

Two top-level categories on the JSON stream, dispatched separately on Flutter:

- **`infra`** — session/protocol events (transcript log, session lifecycle, resume metadata). Existing events stay in this category. Flutter routes them to a backend-state handler.
- **`ui`** — workout-mode events that drive UI changes (timers, exercise transitions, workout start/end). Flutter routes them to the workout-UI handler.

`type` is a dotted string (`namespace.action`). Namespaces: `workout`, `exercise`, `timer`, `error` (+ existing infra: `transcript`, `ready`, `barge_in`, etc.).

`payload` always present, even if empty `{}`. Field names use `snake_case`. Time fields in seconds (int) unless noted. Strings are user-facing labels, not IDs.

> **Why audio isn't enveloped:** wrapping PCM in JSON would require base64 encoding and add ~33% bandwidth + per-chunk parsing overhead in the audio hot path. Binary frames are decoded directly as PCM and queued into the playback buffer with zero allocation. The category/type envelope only applies to the JSON channel.

---

## Existing Infra Events (unchanged)

These already exist on the WebSocket today and are preserved as-is. They get the `category: "infra"` field added.

| Type | Payload |
|---|---|
| `ready` | `{ conversation_id, routine, grace_seconds }` |
| `transcript` | `{ speaker, text }` |
| `barge_in` | `{ interrupted_text }` |
| `resumed` | `{ workout_state_text, is_ending }` |
| `resume_failed` | `{ reason }` |
| `processing_previous` | `{}` |
| `session_summary` | `{ ... }` (existing shape) |
| `session_end` | `{ reason }` |

Note: existing code emits these as bare JSON without the `category`/`type` envelope. Migrating them to the new envelope is part of this PR.

---

## UI Event Catalog (workout mode)

All `category: "ui"`. Workout-mode only — none of these fire outside the workout phase.

### Workout lifecycle

| Type | Fires when | Payload |
|---|---|---|
| `workout.started` | Phase transitions `pre` → `ambient` or `pre` → `assist` (in `session.transition_to_ambient()` / `session_factory.py`). | `{ mode: "ambient" \| "assist", routine_name: string \| null }` |
| `workout.ended` | Phase transitions to `ending`, OR session ends with workout state populated, OR auto-end triggers. Fires once per session. | `{ reason: "user" \| "auto" }` |

### Exercise transitions

| Type | Fires when | Payload |
|---|---|---|
| `exercise.changed` | `WorkoutStateUpdater` finishes mutating state and `current_exercise.name` differs from before. Includes the very first exercise (in which case `from = null`). | `{ from: string \| null, to: string }` |

### Set logging (coarse feedback signal)

| Type | Fires when | Payload |
|---|---|---|
| `set.logged` | `WorkoutStateUpdater` appends a new entry to the current exercise's `entries` list. One event per appended entry (so a compound utterance that logs two sets emits two events). | `{ exercise_name: string, set_number: int }` |

### Routine block transitions (assist mode only)

| Type | Fires when | Payload |
|---|---|---|
| `block.changed` | Assist mode with a routine: user finishes the last exercise of a block and the active block index advances. | `{ from: string, to: string, block_index: int }` |

`block.changed` does not fire in ambient mode (no routine = no blocks). When it fires, `exercise.changed` typically fires immediately after for the first exercise of the new block — Flutter should expect both events in that order.

### Exercise skipped (assist mode only)

| Type | Fires when | Payload |
|---|---|---|
| `exercise.skipped` | User signals "skip [exercise]" and `WorkoutStateUpdater` marks that exercise as skipped in the routine. | `{ exercise_name: string }` |

If skipping the current exercise causes the next one to become active, `exercise.changed` ALSO fires (in that order). The two events are independent signals — Flutter handles each separately (grey out the skipped one, highlight the new current one).

**Important:** `set.logged` is a coarse signal — "set N of exercise X was logged" — NOT a data carrier. It deliberately omits reps, weight, RPE, distance, duration. Those live in workout state and surface via the post-conversation summary. Flutter uses this event to show brief visual feedback (toast, set counter increment, checkmark on the exercise card). It is the replacement for the old beep ack — same purpose (the user knows their log landed), different channel (visual instead of audio).

### Timer lifecycle (rest timer only in PR 1; duration timers in PR 2)

| Type | Fires when | Payload |
|---|---|---|
| `timer.rest_started` | `start_timer` tool result published with valid seconds. Mirrors today's `TimerServiceComponent` behavior, just rerouted. | `{ timer_id: string, total_seconds: int }` |
| `timer.rest_warning` | Existing `TimerAlertEvent(alert_type="warning")` (15 s remaining). | `{ timer_id: string, seconds_remaining: int }` |
| `timer.rest_done` | Existing `TimerAlertEvent(alert_type="done")` (0 s). | `{ timer_id: string }` |
| `timer.rest_cancelled` | A new timer cancels the previous one (existing `_cancel_timer()` path). | `{ timer_id: string }` |

`timer_id` is a backend-assigned string (`rt_<uuid_short>`). Flutter uses it to associate started → warning → done → cancelled. Multiple concurrent rest timers are not supported in PR 1; cancellation of an in-flight timer is supported.

**Future (PR 2 — timer system):** `timer.duration_started`, `timer.duration_stopped` for plank/wall-sit/etc. Payload shape will include `exercise_name` and (on stop) `duration_seconds`. Not implemented in PR 1.

### Errors

| Type | Fires when | Payload |
|---|---|---|
| `error` | Recoverable backend failure (LLM call failed, STT failed, state update failed). | `{ code: string, message: string, recoverable: bool }` |

`code` is a stable string from this set:
- `state_update_failed` — `WorkoutStateUpdater` LLM threw or returned malformed state.
- `responder_failed` — responder LLM threw on a `needs_llm` turn.
- `tool_execution_failed` — a tool (e.g., `start_timer`) raised during execution.
- `unknown_error` — fallback for unexpected exceptions not covered above.

`message` is short, user-safe text. `recoverable: true` means session can continue; `false` means Flutter should end the session and show a failure state.

**Error UI lifecycle:** Flutter auto-dismisses an error toast on the next successful UI event (any non-error event of `category: "ui"`). No explicit `error.cleared` event — keep the protocol thin. If a session goes silent after an error, the toast remains visible until reconnect.

---

## What Is NOT a UI Event

Explicitly out of scope — these stay as state and are NOT sent as events:

- **Set details (reps, weight, RPE, distance, duration).** The fact that a set was logged fires `set.logged` (coarse signal). The actual data values are NOT in the event payload — they live in workout state and surface via post-conversation summary.
- **Weight corrected, exercise skipped.** State changes that aren't UI-relevant in real time. Captured in state, persisted post-session.
- **Beep ack as audio.** Fully removed. No PCM beep, no audio frame. `set.logged` is the visual replacement.

---

## Speech Behavior Table (per event × mode)

For every UI event, two questions: does it fire? and does the AI speak when it fires? Speech and event emission are orthogonal channels. Speech is produced by the existing responder LLM path; events are emitted by the new emitter. Both can fire on the same turn.

| Event | Ambient | Assist |
|---|---|---|
| `workout.started` | event only | event + brief "Let's go" / "Tell me what you're starting with" |
| `workout.ended` | event + brief goodbye | event + brief goodbye |
| `exercise.changed` | event only (silent — ambient is silent gym buddy) | event + brief "Next up: X, N sets of M" if routine specifies, else event only |
| `set.logged` | event only (visual feedback only — replaces the old beep) | event only (visual feedback only — replaces the old beep) |
| `block.changed` | not applicable (no routines in ambient) | event + brief "Warm-up done. Moving to Main workout." |
| `exercise.skipped` | not applicable (no routines in ambient) | event + brief "Skipping [exercise], got it." |
| `timer.rest_started` | event only | event only (existing behavior — no spoken confirmation today) |
| `timer.rest_warning` | event only | event only |
| `timer.rest_done` | event only | event only |
| `timer.rest_cancelled` | event only | event only |
| `error` (recoverable) | event only | event only |
| `error` (non-recoverable) | event + brief "Hit a problem, try again" | event + brief "Hit a problem, try again" |

**Implementation:** the speech column is implemented as a small lookup in the engine (or event emitter). When an event is decided to fire, the table says whether to also invoke the responder for a spoken line. The responder receives context about the event (e.g., "exercise just changed to Pull-ups, routine specifies 3x10 at 30kg, announce it").

---

## Failure Semantics

If the state updater LLM throws an exception or returns a malformed state:

1. **Do NOT emit any state-derived UI events** (`exercise.changed`, `workout.ended`). The state diff is unreliable.
2. **Emit `error`** with `code: "state_update_failed"`, `message: "Couldn't update workout state"`, `recoverable: true`.
3. **Workout state is left untouched** (existing engine behavior — no partial mutation on error).
4. **Subsequent turns continue normally.** The user retries naturally.

If the responder LLM fails on a `needs_llm` turn:
1. **Emit `error`** with `code: "responder_failed"`, `recoverable: true`.
2. **No TTS audio plays.** The user gets the error event and can repeat.

If a tool execution fails (`start_timer` errors, etc.):
1. **Emit `error`** with `code: "tool_execution_failed"`, the tool name in `message`.
2. **Do NOT emit the corresponding `ui.timer.*` event** (the timer never started).

If the WebSocket disconnects mid-event-emission:
- Existing reconnect/resume flow handles this via the `resumed` infra event. UI events fire fresh after reconnect for any subsequent state changes; the events from before the disconnect are not replayed.

---

## Event Ordering Within a Turn

A single user utterance can produce multiple state changes (e.g., "done with bench, starting pull-ups" = exercise change + maybe a final set log). Ordering rule:

1. **Tool-driven events fire first** as their tools resolve (e.g., `timer.rest_started` from a `start_timer` call).
2. **State-derived events fire after `WorkoutStateUpdater` returns**, in deterministic order: `workout.*`, then `exercise.*`. (Set-logging produces no event.)
3. **TTS audio (if any) starts streaming in parallel** with event emission. Events are not blocked on TTS.
4. **`error` events fire as soon as the failure is detected**, replacing any further state-derived emission for that turn.

Events are emitted sequentially on the same WebSocket — Flutter sees them in order. No batching, no atomic groups.

---

## Pre-workout / Standard / Onboarding Mode

**No UI events fire** outside workout mode. The first UI event of any session is `workout.started`, fired when the session phase transitions from `pre` to `ambient` or `assist`. Before that, only existing infra events flow (`ready`, `transcript`, `barge_in`).

Onboarding and standard mode do NOT emit any UI events. Flutter's workout-UI handler is dormant in those modes.

---

## What Changes Where (Backend)

### `calorify/voice/pipeline/components/sound_cue.py`
- **Remove** `_on_tool_result` `play_sound` handling (no more beep PCM injection).
- **Remove** `_on_timer_alert` TTS speech (no more "Time's up" spoken).
- The component either gets deleted entirely or is repurposed as the UI event emitter for timer alerts.

### `calorify/voice/pipeline/components/timer_service.py`
- **No logic changes.** It already publishes `TimerAlertEvent` on the bus.
- Adds a `timer_id` field to `TimerAlertEvent` (so the new emitter can correlate started/warning/done).
- Publishes a new `TimerStartedEvent` (or extends `TimerAlertEvent`) when a timer first begins.

### New: `calorify/voice/pipeline/components/ui_event_emitter.py`
- Subscribes to: `TIMER_ALERT`, `TIMER_STARTED`, `TOOL_RESULT` (start_timer), state-change signals from the engine, phase-change signals from the session.
- Forwards each to a typed JSON UI event on the WebSocket via the `ws_holder` pattern.
- Holds the speech-behavior table; calls the responder's `_speak_fn` when the table says speech accompanies the event.

### `calorify/voice/workout/engine.py`
- **Remove** `_play_beep("ack")` calls in the silent_log path.
- **Add** state-diff detection after `WorkoutStateUpdater` runs: compare old vs new state, publish a `WorkoutStateChanged` internal event with `(old, new)` snapshots.
- **Stop emitting** `TTSChunkEvent` for beep PCM.

### `calorify/voice/ws_server.py`
- **Wrap existing infra events** in the new `{ category, type, payload }` envelope.
- **Subscribe** the new `ui_event_emitter` to publish UI events as JSON.
- No structural changes to the resume / reconnect flow.

### `calorify/voice/pipeline/components/audio_cues.py`
- **Delete** entirely (no more beep PCM generation server-side).

### `calorify/voice/pipeline/core/events.py`
- **Add** internal pipeline event types: `WorkoutStateChanged`, `PhaseChanged`, `UIEvent` (the wrapper that goes onto the WS).
- **Add** Pydantic models for each UI event payload (single source of truth for the wire schema).

### Tests
- **New:** `tests/voice/pipeline/test_ui_event_emitter.py` — for each input pipeline event, assert the right JSON UI event is sent and (separately) whether speech is invoked.
- **New:** integration test — terminal-style harness that connects to the WS, plays canned utterances, asserts the expected event sequence and the absence of beep audio frames.

---

## Out of Scope for This PR

The following are explicitly NOT part of this PR and are deferred to a follow-up:

- **Duration exercises** (plank, wall sit) and `timer.duration_*` events.
- **Auto-rest preferences** (user sets "90s between sets" once, applies forever).
- **Multiple concurrent timers.**
- **Passive time computation** in the post-conversation pipeline.
- **Auto-detection of duration exercises** by exercise name in the state updater prompt.
- **Per-user UI sound preferences.**

These are the timer-system PR (next branch).

---

## Locked Decisions (was "Open Items")

- **`exercise.changed` payload uses `from` / `to`.** Shorter than `previous`/`current`, matches common diff conventions, easier to read in logs.
- **`workout.started` payload includes `routine_name`** (string in assist mode, `null` in ambient). Flutter renders the routine title in the workout view header without needing a second lookup.
- **`workout.ended` does NOT include `duration_seconds`.** Flutter computes it from session start time it already has from the `ready` infra event. No redundant data on the wire.
- **Error UI auto-dismisses** on the next successful UI event. No explicit `error.cleared` event — keeps the protocol thin and avoids a round-trip.
- **No `ui.classifier.decision` telemetry event in PR 1.** Classifier debug logging stays server-side. Can be added later as an `infra` event if observability needs grow, without breaking the UI contract.
- **`error` codes finalized** to four values: `state_update_failed`, `responder_failed`, `tool_execution_failed`, `unknown_error`.

The schema is now locked. Implementation can begin.
