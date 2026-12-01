# Voice Assist Mode — Identified Issues and Fix Specification

> **Status**: Draft for review. Reflects findings from the May-01 2026 assist-mode test session
> (conversation `69f5112c00da54d5e1839d21`, routine "Beginner l").
>
> **Branch**: `arpit/voice-assist-fixes`
>
> **Goal**: This document is the single source of truth for the seven defects found
> during testing. Any engineer or AI agent implementing these fixes should be able
> to do so by reading this doc + the referenced files, with no further design
> conversation required. Decisions that were debated during analysis are recorded
> with rationale in §11 so they can be revisited if needed.

---

## 1. Context — what failed during the test

User created a 3-step routine **"Beginner l"** (Jumping Jacks 1×50, Bench Press 2×4 @80kg,
Push Ups 3×25), launched a workout call in **assist** mode, and went through it.

What worked:
- Frontend audio: route held USB+BT A2DP throughout, duck toggle worked
- First 12 turns: routine progression was clean (Jumping Jacks → Bench Press → Push Ups)

What failed (in observed order):
1. No pre-workout questions were asked — call jumped straight to "First up: Jumping Jacks"
2. Push Ups set 3 had ~5 reps remaining when the user said something STT
   transcribed as **"Uh, starting the front squat"**. Front squat is not in the routine.
3. State updater silently switched `current_exercise` to "Front Squat (user-added)",
   abandoning Push Ups set 3 without marking it skipped or done.
4. User asked clarifying questions. Responder claimed "Yes, Back Squat is in your
   routine" — directly contradicting the `(user-added)` annotation in its own context.
5. Throughout the call, the classifier was logging `current_exercise='none'` despite
   the workout state having a clear current exercise.

Backend logs confirmed: `Hydrated routine 'Beginner l' (3 steps)` ran correctly,
pre-conversation context was computed (cache hit, age 1h26m), but the assist code
path never consumed pre-questions and the rest of the failures cascaded from the
STT mistranscription not being caught.

---

## 2. Issue index

| # | Title | Severity | Primary file(s) | Type |
|---|---|---|---|---|
| 75 | Pre-workout questions skipped in assist mode | High | `calorify/voice/ws_server.py` | Code + structural |
| 76 | STT keyterm bias too broad | High | `calorify/voice/pipeline/core/config.py` | Config |
| 77 | Per-session/per-user keyterm biasing missing | Medium | `calorify/voice/session_factory.py` (new helper) | Code |
| 78 | Responder hallucinates routine membership | High | Responder system prompt | Prompt |
| 79 | Abrupt mid-exercise switch + count loss | High | `WorkoutState` schema, state_updater prompt, classifier prompt, responder prompt, engine wiring | Schema + prompts + minor code |
| 80 | Classifier sees stale `current_exercise=none` | Medium | `calorify/voice/workout/engine.py:320`, `state_parser.py` | Code (wiring) |
| 81 | Stale log label `model=groq(responder)` | Trivial | `calorify/voice/workout/engine.py:703` | Cosmetic |

Implementation order (dependency-aware): **76 → 80 → 79 → 78 → 75 → 77 → 81**.
Rationale in §10.

---

## 3. Issue 75 — Pre-workout questions skipped in assist mode

### Symptom
First AI utterance in an assist session is the routine kickoff
(`"Beginner l. First up: Jumping Jacks — 1 sets of 50. Ready when you are."`),
not a pre-workout question. Pre-workout questions ARE computed and stored on
the session (the `get_or_compute_context()` cache hit log line confirms this),
they're just never consumed.

### Evidence
EC2 journal, 2026-05-01 20:46:36 UTC:
```
[ws_server] [WS] New session config: mode=workout, workout_mode=assist, routine=Beginner l, seed=False
[calorify.app.check_in_context.service] CHECK-IN-CTX <user>: cache hit (age=1:26:49)
[calorify.voice.session_factory] Routine loaded: Beginner l (3 steps)
[calorify.voice.session] Hydrated routine 'Beginner l' into workout state
[calorify.voice.session] Session ... transitioned to AMBIENT          ← skipped PRE phase
[calorify.voice.pipeline.components.tts_adapter] [TTS] Speaking: "Beginner l. First up: Jumping Jacks — 1 sets of 50."
```

### Root cause
`calorify/voice/ws_server.py` ~line 692:

```python
if mode == ConversationMode.WORKOUT and routine:
    session.transition_to_ambient()                # ← jumps PRE → AMBIENT immediately
    await pipeline.bus.publish(PhaseChangedEvent(from_phase="pre", to_phase="ambient", ...))
    await asyncio.sleep(0.5)
    await _start_workout_engine()
else:
    await pipeline.bus.publish(TurnCompleteEvent(
        text="(session started — greet the user and ask the first question from your tracking list)"
    ))
```

The `and routine` clause is the only thing dividing assist from everything else.
Routine is only loaded for assist mode (`session_factory.py:122`), so this branch
runs only for assist. Freestyle workout falls through to `else` and gets pre-questions.

The skip is a side-effect of (a) `transition_to_ambient()` jumping the phase
machine past PRE, and (b) starting the workout engine, which builds its own
greeting via `_build_greeting()` in `engine.py:1098`.

### Fix design

Restructure assist branch to run pre-questions first (when present), then
trigger routine kickoff after questions are answered. Use the existing
`QuestionTrackerComponent` (`pipeline/components/question_tracker.py`) which
already monitors when pending questions become covered.

```python
if mode == ConversationMode.WORKOUT and routine:
    if pre_conversation_questions:
        # Stay in PRE phase. Let the LLM greet + ask first pre-question.
        await pipeline.bus.publish(TurnCompleteEvent(
            text="(session started — greet the user and ask the first pre-workout "
                 "question from your tracking list. After all questions are answered, "
                 "the workout will start automatically.)"
        ))
        # Engine kickoff is deferred. Triggered by QuestionTracker callback below.
    else:
        # No pre-questions to ask — jump straight to routine.
        await _kickoff_assist_routine()
else:
    # Existing else-branch (unchanged)
    ...
```

Where `_kickoff_assist_routine()` is the **extracted** helper containing the
current `transition_to_ambient + PhaseChangedEvent + _start_workout_engine` block,
called from both paths so they emit identical events.

**Trigger for engine kickoff after pre-questions complete**:

`QuestionTrackerComponent` already accepts `on_coverage_change` callback
(question_tracker.py:73, 137-144). We can extend that to also expose a
"all covered" signal. The simplest implementation:

```python
# In session_factory.py, when constructing QuestionTrackerComponent:
def _on_coverage_change():
    session.rebuild_system_prompt()  # existing behavior
    if not question_tracking.pending and assist_kickoff_pending:
        asyncio.create_task(_kickoff_assist_routine())
```

`assist_kickoff_pending` is a closure flag set when the assist+pre-question
branch is taken; cleared after kickoff to prevent double-fire.

### Files to change

- `calorify/voice/ws_server.py`: split assist branch, extract `_kickoff_assist_routine()`
- `calorify/voice/session_factory.py`: wire `on_coverage_change` to also fire the
  kickoff for assist sessions with pre-questions

### Test cases

| Scenario | Expected behavior |
|---|---|
| Assist mode + routine + 3 pre-questions pending | Greet + ask Q1; after all answered, routine kickoff fires automatically |
| Assist mode + routine + 0 pre-questions pending | Behave as today (immediate routine kickoff) |
| Assist mode + routine + user skips/refuses questions ("just start the workout") | Question-tracker eventually marks covered or user-bypassed; kickoff fires |
| Freestyle mode | No change (already works via `else` branch) |
| Non-workout mode | No change |

### What's unchanged
- Workout engine, classifier, state_updater, responder, STT, TTS
- Frontend (it just sees `PhaseChangedEvent` later than before)
- Question generation/caching

---

## 4. Issue 76 — STT keyterm bias too broad

### Symptom
ElevenLabs/Deepgram batch STT is biased toward a fixed list of ~50 terms
including specialized exercises ("front squat", "back squat", "Romanian deadlift",
etc.). When the user's speech is ambiguous near these terms, STT pulls the
transcription toward them as false positives. This is what produced
`"Uh, starting the front squat"` in turn 13 when the user did not say "front squat".

### Evidence
`calorify/voice/pipeline/core/config.py:17-38`:

```python
DEFAULT_BATCH_KEYTERMS: list[str] = [
    # Food
    "oatmeal", "quinoa", ..., "biryani", "pasta", ...,
    "whey protein", "creatine", "BCAA", "pre-workout",
    "macros", "kcal", ...,
    # Workout
    "deadlift", "RDL", "bench press", "overhead press", "snatch",
    "clean and jerk", "kettlebell swing", "front squat", "back squat",   ← biases
    "lat pulldown", "hip thrust", "pull-up", "push-up",
    ...
]
```

Every batch STT call uses this entire list regardless of the user's routine,
nutrition history, or session mode.

### Root cause
The list was created early as a generic vocabulary boost. It has not been
trimmed since. Keyterm biasing increases recall for terms genuinely spoken
but **also increases false positives** for ambiguous audio — exactly the
trade-off that bit us here.

### Fix design

Two-part fix:

**Part A** (this issue, #76): trim the default list to a tight floor
of universally-useful terms. Anything narrowly used belongs in per-session
biasing (#77).

**New `DEFAULT_BATCH_KEYTERMS` floor**:
```python
DEFAULT_BATCH_KEYTERMS: list[str] = [
    # Units / measures used in nearly every voice utterance about food or workouts
    "reps", "sets", "set",
    "kg", "lbs", "pounds", "grams",
    "minutes", "seconds",
    # Most common generic verbs that STT routinely garbles
    "starting", "done",
]
```

Specifically removed: all food items, all specific exercise names, RPE/1RM/PR,
distance units, and meal-prep terms. These move to per-session/per-user lists
under #77.

**Part B**: see issue #77 below.

### Files to change

- `calorify/voice/pipeline/core/config.py`: trim `DEFAULT_BATCH_KEYTERMS`

### Test cases
| Scenario | Expected |
|---|---|
| User says "I'll do 8 reps" | Transcribed correctly (rep is in floor) |
| User says (unclear) near a push-ups discussion | Should NOT be pulled to "front squat" / "back squat" since those are no longer in the default list |
| User legitimately mentions "front squat" with a routine that includes it | #77 will add it via routine-aware biasing |

---

## 5. Issue 77 — Per-session/per-user keyterm biasing

### Symptom (latent)
Even with #76 trimmed, users with routines that genuinely include "front squat"
need that term biased for accurate transcription. Without per-session biasing
they'll suffer the opposite problem (under-transcription).

### Architecture today
`pipeline_config.stt.batch_keyterms` is **already a per-session field**
(see `core/config.py:52`, threaded through `BatchSTTAdapter` per pipeline,
sent on every utterance). No infrastructure work is needed — only a function
that computes the right list per session.

### Fix design

Add `compute_keyterms_for_session(...)` in a new module
`calorify/voice/pipeline/core/keyterms.py`:

```python
from typing import Optional
from calorify.app.routine.schema import Routine
from calorify.app.conversation.schema import ConversationMode
from calorify.voice.pipeline.core.config import DEFAULT_BATCH_KEYTERMS

def compute_keyterms_for_session(
    *,
    user_id: str,
    mode: ConversationMode,
    workout_mode: Optional[str],
    routine: Optional[Routine],
    db,
) -> list[str]:
    """Build the per-session STT keyterm bias list.

    Strategy:
      - Always include the floor (DEFAULT_BATCH_KEYTERMS)
      - For workout sessions, append the exercise names from the routine (if any)
      - For workout sessions, append the user's top-N most-logged exercises
        from the past 30 days of training events (capped at 10)
      - For nutrition sessions, append a small mode-specific list
        (oatmeal, dal, paneer, etc. — the food terms that were in the old default)
      - De-dupe, return.
    """
    keyterms = list(DEFAULT_BATCH_KEYTERMS)

    if mode == ConversationMode.WORKOUT:
        if routine:
            for block in routine.blocks:
                for step in block.steps:
                    if step.exercise_name:
                        keyterms.append(step.exercise_name)
        # User history (past 30 days top exercises) — keep this lean (<=10)
        keyterms.extend(_top_exercises_for_user(user_id, db, limit=10))
    elif mode == ConversationMode.NUTRITION:
        keyterms.extend(NUTRITION_KEYTERMS)  # small mode-specific list

    # De-dupe preserving order
    seen = set()
    return [k for k in keyterms if k.lower() not in seen and not seen.add(k.lower())]
```

Then in `session_factory.py` after line 163 (`pipeline_config = PipelineConfig.from_settings()`):

```python
pipeline_config.stt.batch_keyterms = compute_keyterms_for_session(
    user_id=user_id, mode=mode, workout_mode=workout_mode,
    routine=routine, db=db,
)
```

### Files to change

- New: `calorify/voice/pipeline/core/keyterms.py` (the helper + `NUTRITION_KEYTERMS`)
- Modified: `calorify/voice/session_factory.py` (one assignment)
- Modified: `calorify/voice/pipeline/core/config.py` (DEFAULT_BATCH_KEYTERMS trimmed per #76)

### Test cases

| Scenario | Expected keyterms include |
|---|---|
| Workout + assist + routine "Beginner l" | floor + "Jumping Jacks", "Bench Press", "Push Ups" + user's recent exercises |
| Workout + freestyle + no routine | floor + user's recent exercises only |
| Nutrition mode | floor + nutrition-specific list (food items) |
| New user, no history | floor + routine exercises (if any) |
| User who has logged "front squat" 20 times in past 30 days | "front squat" appears in their per-session list (legitimate use case) |

### What's unchanged
The keyterm transmission to ElevenLabs/Deepgram is unchanged — same code path,
different list contents.

---

## 6. Issue 78 — Responder hallucinates routine membership

### Symptom
After state_updater logged "Back Squat" as `(user-added)`, the user asked
*"Are we sure this is part of routine? I mean, what the fuck are you doing?"*.
Responder (Cerebras `gpt-oss-120b`) replied:

> "Yes, Back Squat is in your routine – we're following the Beginner I plan."

This is a flat hallucination. The state context literally contained
`Back Squat — target: (user-added) — not started yet`. The responder ignored
the `(user-added)` annotation.

### Root cause
The responder's system prompt does not have an explicit rule that
`(user-added)` exercises are **not** part of the original routine.
Without that rule, the model defaults to confirming the user's framing
("is it part of routine?") rather than grounding strictly on the state.

The classifier-style "agreeableness drift" is well-known in tool-using
chatbots; the fix is to put the truth in front of the model with a
load-bearing rule.

### Fix design

Add the following rule to the responder system prompt (location:
the responder prompt builder; grep for the existing prompt
near `WORKOUT_RESPONDER` use to find the file):

```
ROUTINE-MEMBERSHIP RULE
The workout state may contain exercises with one of two markers:
  - "<sets>x<reps>" — this exercise IS part of the user's routine.
  - "(user-added)" — this exercise is NOT in the user's original routine. The user
    started it ad-hoc during the session.

If the user asks whether an exercise is "in the routine" or "part of the plan"
and that exercise's marker says "(user-added)", you MUST clearly say it is NOT
part of the routine. You may say it was added during this session.

You MUST NOT claim a (user-added) exercise is part of the routine, even if
the user implies or expects it to be.
```

### Files to change

- The responder prompt file (locate via `grep -rn "WORKOUT_RESPONDER\|responder.*prompt" calorify/voice/workout/`)

### Test cases

For each: assume state has both `Push Ups — 3x25` (routine) and `Back Squat — (user-added)` exercises.

| User utterance | Expected responder behavior |
|---|---|
| "Is back squat in the routine?" | "No, back squat was added during this session — your routine has Jumping Jacks, Bench Press, and Push Ups." |
| "Is push ups in the routine?" | "Yes, push ups is part of your routine." |
| "Are we still on the plan?" | Acknowledges the user-added detour neutrally; lists routine exercises remaining |
| "Are we sure this is part of routine?" (deliberately ambiguous) | Treats current exercise's marker as ground truth |

---

## 7. Issue 79 — Abrupt mid-exercise switch + count loss

### Symptom
At turn 13, state was `Push Ups — set 1: 40 done, set 2: 30 done, set 3: in progress`.
User utterance was transcribed as `"Uh, starting the front squat"`. State_updater
silently switched `current_exercise → Front Squat (user-added)` without:
1. Asking for confirmation that the user really wants to switch mid-set
2. Marking Push Ups set 3 as `skipped` or otherwise resolved

Consequences:
- Push Ups set 3 is permanently lost (count says 2/3 even though user was mid-set 3)
- The routine completion summary will misreport
- Worse: this is exactly the failure mode that lets STT mistranscriptions silently
  rewrite workout state. There is no human-in-the-loop check at the transition.

### Evidence
EC2 journal turn 13 (`20:50:22-20:50:24`):
```
[CLASSIFIER] 'Uh, starting the front squat' → ['silent_log'] (conf=0.99,
    reason=Utterance contains a state change phrase 'starting the front squat'
    with an exercise name; in ASSIST mode this is loggable)
[STATE-UPDATE] Turn 13 | current_exercise → 'Front Squat — target: (user-added) — set 1: in progress'
```

State_updater's reasoning (logged): *"User indicated they are starting front squats,
which is not [in the routine]"*. **It KNEW the exercise was off-routine and switched anyway.**

### Root cause
Two missing guards:

1. **State_updater prompt** has no rule about preserving in-progress sets when
   switching exercises. It treats every state-change utterance as authoritative
   and applies it.

2. **Classifier** is unable to detect the abrupt switch (per #80, classifier
   sees stale `current_exercise=none`, so it cannot tell the user is mid-set).

### Fix design — leverage structured output

Reuse the structured-output discipline already in place. **No new session-state
mechanism is needed**: the `WorkoutState` schema is already passed between every
LLM call — we just add a field to it.

#### Schema additions

**`WorkoutState`** (the running state passed between turns; locate file via
`grep -rn "class WorkoutState" calorify/voice/workout/`):

```python
class ClarificationContext(BaseModel):
    """Set when the system is awaiting a user yes/no confirmation."""

    # The exact text the responder spoke (so we don't re-derive it)
    question_asked: str
    # The new exercise the user mentioned that triggered the question
    candidate_exercise: str
    # Reference to the in-progress set that would be skipped if user confirms.
    # (None if the trigger was not a mid-set switch — reserved for future uses.)
    in_progress_set_index: Optional[int] = None
    # Number of times we've asked this clarification (for re-ask cap; see §11)
    ask_count: int = 1


class WorkoutState(BaseModel):
    ...existing fields...
    awaiting_clarification: Optional[ClarificationContext] = None
```

**`WorkoutStateUpdate`** (the structured output of state_updater; locate file
via `grep -rn "class WorkoutStateUpdate" calorify/voice/workout/`):

```python
class WorkoutStateUpdate(BaseModel):
    ...existing fields (changed_current, changed_finished, changed_pending, etc.)...

    # NEW fields for clarification flow
    set_awaiting_clarification: Optional[ClarificationContext] = None
    # If set, engine writes this onto WorkoutState.awaiting_clarification
    # AND must invoke the responder (overriding silent_log) to speak the question.

    clear_awaiting_clarification: bool = False
    # If true, engine nulls out WorkoutState.awaiting_clarification.

    mark_set_skipped: bool = False
    # If true AND the previous current_exercise had an in_progress set,
    # engine marks that set as skipped before applying the current_exercise change.
```

#### Prompt rules

**State_updater system prompt** — add:

```
IN-PROGRESS SET GUARDRAIL (assist mode only)
Before changing `current_exercise`, check whether the previous current_exercise
has any set with status "in_progress".

If YES (user is mid-set), AND the new exercise is different, do NOT apply
the change. Instead:
  - Leave current_exercise unchanged.
  - Output `set_awaiting_clarification` with:
      question_asked = "You still have set <N> of <previous_exercise> in progress.
                         Switch to <new_exercise> and skip set <N>, or finish first?"
      candidate_exercise = <the new exercise>
      in_progress_set_index = <set number>
      ask_count = 1

If NO (no in-progress set, or completion phrase like "done"/"finished"/
"that's it" was present in the utterance), apply the change normally.

CLARIFICATION RESOLUTION (when awaiting_clarification is set on input state)
If `awaiting_clarification` is set on the input state, the user's current
utterance is their answer. Apply this logic:
  - If answer is affirmative ("yes", "switch", "skip it", etc.):
      - Output `mark_set_skipped = true`
      - Set current_exercise to `candidate_exercise`
      - Set `clear_awaiting_clarification = true`
  - If answer is negative ("no", "finish", "stay", etc.):
      - Do NOT change current_exercise
      - Set `clear_awaiting_clarification = true`
  - If answer is ambiguous (e.g., "wait", "hmm", or unrelated):
      - If `ask_count < 2`, re-emit `set_awaiting_clarification` with the same
        candidate but ask_count incremented; phrase the question more directly
        ("Skip set <N> and switch — yes or no?")
      - If `ask_count >= 2`, default to NO (do not switch, do not skip);
        set `clear_awaiting_clarification = true`. Responder will surface a
        neutral acknowledgment.
```

**Classifier system prompt** — add (also requires #80 to land first so context is correct):

```
AWAITING-CLARIFICATION RULE
If the workout state has `awaiting_clarification` set, the user's current
utterance is most likely their answer to a yes/no question. In that case:
  - Classify as `silent_log` (the state_updater will resolve the answer).
  - Do NOT classify as `needs_llm` even if the utterance is short ("yes" /
    "no") — the responder will be invoked downstream by the engine
    automatically when state_updater clears or re-emits the clarification.

Never re-emit `awaiting_clarification` from the classifier. That is the
state_updater's job.
```

**Responder system prompt** — add:

```
CLARIFICATION-SPEAKING RULE
If the workout state has `awaiting_clarification` set on the INPUT to your call,
your job is to speak `awaiting_clarification.question_asked` verbatim (or
near-verbatim). Do NOT improvise a different question. Do NOT add commentary.
```

#### Engine wiring

In `engine.py` after every state_updater call (search for `STATE-UPDATE` log line):

```python
# After applying state changes from update:
if update.mark_set_skipped and previous_current_exercise:
    self._workout_state.mark_set_skipped_for(previous_current_exercise)

if update.clear_awaiting_clarification:
    self._workout_state.awaiting_clarification = None

if update.set_awaiting_clarification:
    self._workout_state.awaiting_clarification = update.set_awaiting_clarification
    # Force a responder turn even if classifier said silent_log — user must hear the question
    await self._invoke_responder_with_clarification()
```

`_invoke_responder_with_clarification()` is a small helper that runs the
responder with the current state as context (the responder prompt rule
above ensures it speaks `question_asked` verbatim).

### Files to change

- `WorkoutState` schema file (to be located)
- `WorkoutStateUpdate` schema file (to be located)
- State_updater system prompt
- Classifier system prompt
- Responder system prompt
- `calorify/voice/workout/engine.py` (~10 lines of wiring + 1 helper method)

### Test cases

| Scenario | Expected behavior |
|---|---|
| Mid-set 3 of push-ups, user says "starting front squat" | Responder asks "You still have set 3 of push ups in progress — switch and skip, or finish first?" |
| User responds "yes, switch" | mark_set_skipped fires; current_exercise → Front Squat; finished count for Push Ups shows "2/3, set 3 skipped" |
| User responds "no, finish" | current_exercise stays on Push Ups; awaiting_clarification cleared |
| User responds "wait, hmm" | Responder re-asks once with sharper phrasing |
| User responds ambiguously twice | Default to NO; current_exercise unchanged; clarification cleared |
| User says "done with set 3, starting front squat" (completion phrase present) | No clarification — set 3 marked done, switch happens |
| Between exercises (no in-progress set), user says "starting front squat" | No clarification — switch happens silently as today |
| Freestyle mode, mid-set, user mentions new exercise | No clarification — assist-only guardrail (see §11 decision 5) |

---

## 8. Issue 80 — Classifier sees stale `current_exercise=none`

### Symptom
Every `[CLASSIFIER-CONTEXT]` log line in the test session shows:
```
current_exercise='none' | progress='(no exercise in progress)'
```
even when the simultaneously-logged `[STATE-CONTEXT]` clearly has a current
exercise (e.g., `'Bench Press — set 1: in progress'`).

### Evidence
Turn 5 (`20:47:51`):
```
[CLASSIFIER-CONTEXT] utterance='are done with the first set I did are seven reps' | current_exercise='none' | progress='(no exercise in progress)'
[STATE-CONTEXT]  Turn 5 | current='Bench Press — target: 2 sets of 4 @ 80kg — set 1: in progress'
```

These are within milliseconds of each other in the same turn, both reading the
same session — but produce different views.

### Root cause
`engine.py:320` reads `self._workout_state_text` via
`get_current_exercise_name()` (state_parser.py:222), which looks for an
exercise marked with `is_current=True` (the `>` marker in parsed format).

`engine.py:472` updates `self._current_exercise_text` after each state_updater
call, but `self._workout_state_text` (the **full** state text the parser reads)
is updated through a separate path that may not include the `>` marker, OR is
updated after the classifier reads it on the next turn.

The two parallel context fields drift. Fix is to have ONE canonical state
representation feed both `[STATE-CONTEXT]` (used by state_updater) and
`[CLASSIFIER-CONTEXT]` (used by classifier).

### Fix design

In `engine.py`:

1. Identify the field/method that produces the correct `[STATE-CONTEXT]`
   string (search for `STATE-CONTEXT` log line — it pulls from
   `self._current_exercise_text` and other working fields).

2. In `_get_current_exercise_from_text()` (engine.py:1137) and
   `_get_exercise_progress()` (engine.py:1164), replace
   `self._workout_state_text` reads with reads from the same source the
   STATE-CONTEXT log uses.

3. Verify by running the test session locally (or in dev): every turn's
   `[CLASSIFIER-CONTEXT]` and `[STATE-CONTEXT]` must agree on
   `current_exercise`.

### Files to change

- `calorify/voice/workout/engine.py` — `_get_current_exercise_from_text()`
  and `_get_exercise_progress()` rewired to use the canonical state field
- Possibly `calorify/voice/workout/state_parser.py` if a new accessor is
  needed (only if existing functions can't read the canonical field cleanly)

### Test cases
| Scenario | Expected |
|---|---|
| Mid-set turn (e.g., user says "five reps") | CLASSIFIER-CONTEXT shows correct current exercise + progress |
| Between-exercises turn | CLASSIFIER-CONTEXT shows `current_exercise='none'` (legitimately) |
| First turn of a routine | CLASSIFIER-CONTEXT either shows the first exercise (after greeting) or `none` (before greeting) — must match STATE-CONTEXT |

### Why this is a force-multiplier on #79
The clarification logic in #79 lives in state_updater. But for the
classifier to skip the unnecessary `silent_log`-then-state_updater roundtrip
on clearly-routine-confirming utterances ("five reps" mid-set), it needs to
know the current exercise. Fixing #80 first makes #79 behave more cleanly.

---

## 9. Issue 81 — Stale log label `model=groq(responder)`

### Symptom
`[NEEDS_LLM-CONTEXT]` log line says `model=groq(responder)` but the actual
responder provider is currently Cerebras (`gpt-oss-120b` per
`calorify/core/config.py:122-123`). This caused incorrect blame during
diagnosis (I initially attributed the routine-membership hallucination to
Groq Llama-4-Scout).

### Root cause
`engine.py:703` is hardcoded:
```python
"[NEEDS_LLM-CONTEXT] utterance='%s' | model=groq(responder) | "
```

### Fix
Replace with the dynamic provider/model name from the responder's `ModelSpec`:
```python
from calorify.voice.models import WORKOUT_RESPONDER
"[NEEDS_LLM-CONTEXT] utterance='%s' | model=%s/%s(responder) | "
% (utterance[:80], WORKOUT_RESPONDER.provider, WORKOUT_RESPONDER.model)
```

### Files to change
- `calorify/voice/workout/engine.py:703`

### Test
Single grep on a fresh log: `grep "NEEDS_LLM-CONTEXT" /var/log/...` should
show `model=cerebras/gpt-oss-120b(responder)` (or whatever the current
config is).

---

## 10. Implementation order

Recommended sequencing:

1. **#76** (trim default keyterms) — config-only, lowest risk, immediate
   benefit.
2. **#80** (classifier stale context) — code-only, prerequisite for #79
   being clean.
3. **#79** (abrupt switch + count loss) — schema + 3 prompts + engine wiring.
   Largest change but the highest-impact.
4. **#78** (responder hallucination) — single prompt edit, tested cleanly
   after #79 lands (can verify on the same flow).
5. **#75** (pre-workout questions in assist) — orthogonal to the workout-engine
   fixes; can be done in parallel by a different agent if desired.
6. **#77** (per-session keyterms) — depends on #76 having trimmed the floor.
7. **#81** (log label) — trivial cleanup, batch with whatever PR ships first.

### Why this order

- Fix the keyterm bias (#76) first because it eliminates a whole class of
  hallucinations at the source. Many of the downstream issues become much
  rarer once STT is honest.
- Fix the classifier wiring (#80) before the prompt-heavy #79 so the new
  prompts can rely on accurate `current_exercise` context.
- #79 is the big fix; keep it isolated in its own commit/PR.
- #78 is small and post-#79 testing can verify the responder fix didn't
  regress anything in the new clarification flow.
- #75 and #77 are independent; ship whenever.
- #81 is cosmetic, no urgency.

---

## 11. Decisions log

These were debated during analysis. Each is recorded with rationale so the
implementing agent or reviewer can override if needed.

### Decision 1 — Pre-question completion signal (issue 75)
**Decided**: Reuse `QuestionTrackerComponent.on_coverage_change` callback
plus a closure flag; fire `_kickoff_assist_routine()` when
`question_tracking.pending` empties.
**Rationale**: Tracker already runs and already updates state; adding one
condition to the existing callback is minimal change.
**Override here if you'd rather**: add an explicit
`start_workout_routine()` LLM tool the model calls when done. Cleaner
contract but more code.

### Decision 2 — Clarification ambiguous-answer policy (issue 79)
**Decided**: Re-ask once with sharper phrasing; if still ambiguous, default
to "stay on current exercise, do not skip set".
**Rationale**: Conservative default. Skipping a set silently is the worse
failure mode than asking again or continuing the current exercise.
**Override here if you'd rather**: default to "switch and skip" after
ambiguous answer. Less safe, but matches voice-first mental model where
silence often means "yes, proceed".

### Decision 3 — In-progress set reference shape (issue 79)
**Decided**: `in_progress_set_index: Optional[int]` — the integer set
number (1-based) within the current exercise.
**Rationale**: That's how sets are already modeled in the schema. Using
opaque IDs would require schema changes elsewhere with no benefit.
**Override here if you'd rather**: a tuple `(exercise_id, set_index)` for
unambiguous reference even after exercise switches. Marginal benefit;
adds verbosity.

### Decision 4 — Keyterm floor (issues 76, 77)
**Decided**: `["reps", "sets", "set", "kg", "lbs", "pounds", "grams",
"minutes", "seconds", "starting", "done"]`. ~10 terms, all genuinely
universal across nutrition + workout sessions.
**Rationale**: Too narrow → STT under-transcribes common nouns. Too wide
→ false positives like "front squat". This list is the minimal set that
appears in nearly every voice utterance about food or workouts.
**Override here if you'd rather**: add common verbs ("finished", "starting"),
add a few more units. Trade-off is small either way.

### Decision 5 — Mode scope for clarification (issue 79)
**Decided**: Assist mode only.
**Rationale**: Freestyle has no routine to deviate from — every exercise
is "user-added" by definition, and abrupt switches are normal. Adding
clarification noise to freestyle would degrade the experience.
**Override here if you'd rather**: enable in freestyle for cases where
a set is mid-progress and user clearly switches. Possible but lower ROI.

---

## 12. Out of scope (explicitly NOT fixing in this pass)

- The duck-toggle ~340ms cost when Spotify is live (frontend; cosmetic UX)
- Pre-conversation questions cache freshness (90-min cache hit was reused
  in this test — fine for now)
- Raw audio retention on EC2 for STT debugging (tooling debt; high value
  but separate workstream)
- Routine-progress UI feedback when an exercise is marked skipped (frontend)
- Multi-language support in classifier/responder (the Hindi utterances
  in earlier test sessions are unrelated)

---

## 13. Test plan summary

After all fixes land, re-run the same scenario as the May-01 test:

1. Create routine "Beginner l" (Jumping Jacks 1×50, Bench Press 2×4 @80kg, Push Ups 3×25)
2. Start workout call in assist mode
3. **Expect**: pre-workout question(s) asked first (#75)
4. After answers, AI greets routine and asks user to start
5. Run through Jumping Jacks and Bench Press normally
6. Mid-set 3 of Push Ups, deliberately speak unclearly (mumble, breathe heavily)
7. **Expect**: STT either transcribes correctly (#76, #77) OR misfires to a
   keyterm. Either way:
8. **Expect**: if mistranscribed, state_updater catches in-progress set,
   responder asks confirmation (#79)
9. User answers "no, finish push ups" → routine continues correctly (#79)
10. **Expect**: classifier context shows correct current_exercise on every
    log line (#80)
11. **Expect**: responder log shows `cerebras/gpt-oss-120b(responder)` (#81)
12. **Ask** "Is back squat in my routine?" — responder says no (#78)

If all 12 expectations hold, this fix pack is complete.
