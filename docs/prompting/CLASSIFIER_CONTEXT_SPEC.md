# Classifier Context Specification

The decided context contract for the workout classifier (`TurnClassifier` in
`calorify/voice/workout/classifier.py`). This doc is the **specification** —
what context the classifier will receive, **how it should consume each
field**, and **how the fields interact**.

This is the input artifact for the prompt-writing phase. The next document
(`docs/prompting/CLASSIFIER_PROMPT_v2.md` — to be written) will be the
prompt itself, written against this spec.

**Companion docs:**
- `PROMPT_ENGINEERING.md` — general prompt structural guide
- `CLASSIFIER_CONTEXT_AUDIT.md` — the analysis that produced this spec

---

## The governing principle

**Context is only as good as how it's used. Misused context poisons decisions
more than missing context would.**

A model handed an unfamiliar context field will invent its own rules for
consuming it — and those rules are usually wrong, often in subtle ways that
don't surface until a specific edge case hits production. Every context field
in this spec must therefore have:

1. **A clear semantic** — what does this value represent, exactly?
2. **A consumption rule** — when does the model attend to it, when does it
   downweight it?
3. **Documented interactions** — how does it modulate or get modulated by
   other context fields?
4. **A failure mode** — what bad behavior would emerge if the model
   misinterprets this field?

Adding context without these four is a regression, not an improvement.

---

## Decided context fields

Each field below is part of the classifier's context contract. The
"Consumption rule" line is what the prompt must say to the model. The
"Interacts with" and "Failure mode if misused" sections are what the prompt
writer must protect against.

### 1. `utterance`

- **What:** The user's transcribed text for this classification turn.
- **Source:** STT output (passed as the user message, not templated into the system prompt).
- **Consumption rule:** This is the primary subject of classification.
  Everything else is context for interpreting it.
- **Interacts with:** Everything. All other context is in service of routing
  this field correctly.
- **Failure mode if misused:** Not applicable — this is the input itself.

### 2. `voice_band` and `voice_score` (paired)

- **What:**
  - `voice_band`: `CONFIDENT` (score ≥ 0.5) / `AMBIGUOUS` (0.3-0.5) /
    `NOT_USER` (< 0.3) / `n/a` (gate disabled — dev only)
  - `voice_score`: the underlying ECAPA cosine value
- **Source:** Speaker gate in `batch_stt_adapter.py`. Always paired with the
  utterance; never standalone.
- **Consumption rule:**
  - `CONFIDENT`: classify by content alone; trust user-intent inferences.
  - `AMBIGUOUS`: tighten content rules; require stronger evidence (e.g.,
    workout data tied to the current exercise) before routing as
    `silent_log`. Off-topic + AMBIGUOUS → `ignore`.
  - `NOT_USER`: hard-forced to `ignore` (this rule should actually be enforced
    in code before the LLM call — see Trapdoor T3 below).
  - `n/a`: dev-only state (voice enrollment not completed). Treat as
    universal-rules-only; no voice-band modulation. Not a production case.
- **Interacts with:**
  - **Timestamps on `recent_turns`** (field 8): the temporal pattern of past
    utterances is reliable only to the degree those past utterances were
    confidently the user. See Interaction I1 below.
- **Failure mode if misused:** Treating AMBIGUOUS as CONFIDENT → background
  speech logged as workout data. Treating CONFIDENT as AMBIGUOUS → legitimate
  user utterances get over-suppressed.

### 3. `workout_mode`

- **What:** `assist` (routine selected; AI is active coach) or `ambient`
  (no routine; AI is passive logger).
- **Source:** `WorkoutState.workout_mode`. Fixed at session start; does not
  change mid-call.
- **Consumption rule:** Modulates the routing aggressiveness for
  `needs_llm`:
  - `assist`: AI engages when user addresses it about workout topics.
    Off-topic questions → `ignore` (NOT `needs_llm`).
  - `ambient`: AI engages only on explicit address ("hey", "ai", timer
    keywords). Default is silence.
- **Interacts with:** `routine_exercises` (field 10) is present only when
  mode is `assist`.
- **Failure mode if misused:** Loose `assist` rule causing AI to respond to
  every direct question regardless of topic. This is the exact failure mode
  in issue #22.

### 4. `awaiting_clarification`

- **What:** Either `(none)` or a structured summary:
  `candidate_exercise`, `in_progress_exercise`, `in_progress_set_index`,
  `ask_count`.
- **Source:** StateUpdater's open clarification context.
- **Consumption rule:**
  - When set (not `(none)`): the user is responding to a yes/no question the
    AI asked. Default routing is `silent_log` so the state-updater can
    interpret yes/no and act.
  - **BUT** if `ask_count >= 2` AND the current utterance contains explicit
    frustration markers (repeated "I said", emphatic "no", repetition of
    the same content), escalate to `needs_llm` so the responder can break
    the loop. This is the fix for issue #20.
- **Interacts with:** `ai_last_message` (field 7) — the AI's last message
  IS the clarification question, useful for disambiguating the user's
  response.
- **Failure mode if misused:** Indefinite clarification loop (current bug
  #20). Or breaking out of legitimate clarifications too aggressively.

### 5. `current_exercise`

- **What:** Free-text name of the active exercise (e.g., "Bench Press").
- **Source:** Parsed from StateUpdater's current_exercise_text.
- **Consumption rule:** Use as the "active context" — utterances referring
  to an exercise name that isn't this one are either (a) a misspeak/STT error
  if phonetically similar, (b) a legitimate switch intent, or (c) a
  reference to a past or future exercise. Disambiguate using
  `routine_exercises` (field 10).
- **Interacts with:** `routine_exercises`, `exercise_progress`,
  `workout_state_blocks` (field 11).
- **Failure mode if misused:** Treating any exercise name in the utterance
  as a switch intent (current bug — caused issue #19's clarification loop).

### 6. `exercise_progress`

- **What:** Free-text describing the current exercise's progress within the
  full state block. E.g., "Bench Press — target: 2 sets of 4 @ 80kg —
  set 1: 10 reps (done), set 2: in progress".
- **Source:** StateUpdater's full `_current_exercise_text`.
- **Consumption rule:** Use for fine-grained reasoning about set numbering.
  If the user says "starting set 1" but progress shows set 1 already done,
  treat as suspect — possibly a misspoke set number, possibly a genuine
  restart request. Flag for clarification rather than silently routing.
- **Interacts with:** `workout_state_blocks` (field 11) which adds the
  finished and pending exercises beyond just the current.
- **Failure mode if misused:** Silently accepting set-number regressions
  (issue #21).

### 7. `ai_last_message` (NEW — currently dead param)

- **What:** The AI's most recent spoken/written message.
- **Source:** Engine's history — most recent entry with `speaker="ai"`.
  Already in the classifier function signature as `last_ai_message`; just
  needs to be templated into the prompt.
- **Consumption rule:**
  - When the current utterance is a short reply ("yes", "no", "what?",
    "okay", "sure"), use the AI's last message to determine if the reply
    is an answer to a question, an acknowledgment, or unrelated.
  - When the AI just asked a workout-related question, a yes/no answer
    likely routes to `silent_log` (state-updater handles it).
  - When AI's last message was an off-topic response, a follow-up reply
    is likely also off-topic → `ignore`.
- **Interacts with:** `awaiting_clarification` (field 4) — when
  clarification is open, the AI's last message IS the clarification
  question. They reinforce each other.
- **Failure mode if misused:** Treating every short utterance as a reply
  to AI when it might be a reply to a person nearby. Mitigate via voice
  band signal (field 2).

### 8. `recent_turns` (EXPANDED — now with timestamps, voice scores, classification labels)

- **What:** Last N turns of conversation. Each turn carries:
  - `speaker`: `user` or `ai`
  - `text`: the utterance
  - `timestamp_offset`: seconds before the current utterance (e.g., `-12s`)
  - `voice_band` (for user turns only): CONFIDENT / AMBIGUOUS / NOT_USER /
    n/a — the voice band of THAT historical utterance
  - `classification` (for user turns only): `silent_log` / `needs_llm` /
    `ignore` — what the classifier routed it as
- **Source:** Engine's `_history` with timestamp and voice score fields
  added (current state stores text + speaker only; needs expansion).
- **Window size:** Open question — currently 3, likely should be 5 or
  time-bounded (e.g., last 60 seconds, capped at 7 turns).
- **Consumption rule:**
  - Use temporal pattern (close-in-time clusters suggest single thought;
    long gaps suggest fresh context) as primary signal for short ambiguous
    utterances.
  - **Weight the temporal pattern by voice_band confidence on each turn:**
    - CONFIDENT past turn: temporal pattern is reliable.
    - AMBIGUOUS / NOT_USER past turn: discount that turn's contribution to
      the pattern.
  - **Treat past classifications as informational, not authoritative.**
    A streak of `ignore` routings suggests the user has been off-topic, but
    re-evaluate the current utterance on its own merits. Do not assume
    past classifications were correct.
- **Interacts with:**
  - **`voice_band`** (field 2): paired interpretation, see Interaction I1.
  - **`ai_last_message`** (field 7): the most recent AI turn in recent_turns
    is the AI's last message — same value, different framing.
  - **Recent classifier decisions:** captured as the `classification` field
    on each user turn. Subject to Trapdoor T1.
- **Failure mode if misused:**
  - Self-reinforcing routing loops if past classifications are treated as
    ground truth (Trapdoor T1).
  - False inference about user flow when past turns were from background
    (mitigated by voice_band field on each turn).

### 9. `time_into_session_minutes` (NEW)

- **What:** Minutes elapsed since the workout call started (e.g., `4.2`).
- **Source:** `datetime.now() - conversation.started_at`. Computed at
  classifier call site.
- **Consumption rule:** Workouts have arc. Use as a soft prior:
  - Early (0-2 min): pre-workout chitchat is common; off-topic content
    more likely.
  - Middle (2-N min): primary working sets; expect workout-data utterances
    to dominate.
  - Late (last 1-2 min before end): cooldown, decompression, summary
    questions more common.
- **Interacts with:** `workout_mode` — the arc is different for ASSIST
  (defined progression) vs AMBIENT (open-ended).
- **Failure mode if misused:** Over-applying the prior — e.g., refusing
  to classify workout data as `silent_log` early in the call because
  "it's pre-workout time." Keep as a soft prior, not a hard rule.

### 10. `routine_exercises` (NEW — ASSIST mode only)

- **What:** List of exercises in the user's selected routine, each with
  name + target. E.g.:
  ```
  - Jumping Jacks (1 set x 50)
  - Bench Press (2 sets x 4 @ 80kg)
  - Push Ups (3 sets x 25 @ bodyweight)
  ```
- **Source:** `Routine.blocks[].steps[]` loaded at session start.
  Available on engine as `_routine_text`. Already cached per session.
- **Conditional:** Present only when `workout_mode == "assist"`. In
  AMBIENT mode this field is absent entirely (not just empty).
- **Consumption rule:**
  - When the utterance mentions an exercise name not in this list, check
    phonetic similarity to a name IN the list:
    - High similarity (≤ 2 char edits) + the in-list exercise is the
      `current_exercise`: likely STT mishearing of the current exercise.
      Route as `silent_log`. (Fix for issue #19.)
    - High similarity + the in-list exercise is in `pending` or
      `finished`: ambiguous — could be misspeak OR legitimate reference
      to past/future exercise. Default to silent_log, let state-updater
      reason.
    - Low similarity: legitimate switch intent (user wants a new
      exercise). Route as appropriate (silent_log with state-updater
      handling, OR needs_llm if user is asking permission).
- **Interacts with:**
  - `current_exercise` (field 5): the active comparison anchor.
  - `workout_mode` (field 3): only present when assist.
- **Failure mode if misused:**
  - Treating EVERY exercise mention as a misspeak of current → blocks
    legitimate exercise switches.
  - Treating EVERY non-routine exercise as a switch intent → cascades
    into the clarification trap of issue #19.

### 11. `workout_state_blocks` (NEW — expanded workout state)

- **What:** Beyond just `current_exercise` and `exercise_progress`, the
  classifier also gets the finished and pending exercise blocks. E.g.:
  ```
  FINISHED:
    - Jumping Jacks (1 set, ~100 reps done)
  CURRENT: Bench Press (set 1: 10 reps done, set 2: in progress)
  PENDING:
    - Push Ups (3 sets x 25 @ bodyweight)
  ```
- **Source:** Engine's `_finished_text` + `_pending_text` combined with
  `_current_exercise_text`.
- **Consumption rule:**
  - When the user mentions an exercise from `finished`: likely a reference
    or correction to a past exercise.
  - When the user mentions an exercise from `pending`: likely a forward
    transition intent.
  - When the user says "starting the first set" but the named exercise
    has already finished sets: suspect — flag for clarification rather
    than silently routing.
- **Interacts with:** `current_exercise`, `exercise_progress`,
  `routine_exercises`.
- **Failure mode if misused:** Over-eager flagging of every regression as
  suspect → constant clarifications.

### 12. `utterance_turn_state` (NEW)

- **What:** `DONE` or `MID_SENTENCE_TIMEOUT` — whether the turn detector
  confidently concluded the user was done speaking, or whether we timed
  out and processed an incomplete thought.
- **Source:** `turn_detector` component's final classification before
  passing to the workout engine.
- **Consumption rule:**
  - `DONE`: the utterance is a complete thought. Classify with normal
    confidence.
  - `MID_SENTENCE_TIMEOUT`: the utterance is a fragment. Apply additional
    skepticism:
    - Numbers in fragments are less trustworthy
    - Exercise names in fragments may be incomplete
    - Lean toward lower confidence; consider routing borderline cases to
      `ignore` (await more user speech) rather than acting on incomplete
      data.
- **Interacts with:** None directly. It's a per-utterance metadata signal.
- **Failure mode if misused:**
  - Always ignoring MID_SENTENCE fragments → loses the legitimate signal
    when the user pauses mid-statement and the system correctly bails.
  - Always trusting MID_SENTENCE fragments → acts on incomplete data
    (current behavior).

---

## Context interactions (load-bearing pairings)

These are the cross-field interpretations the prompt must explicitly call
out. They are *not* derivable from the fields in isolation; the model needs
the interaction rule stated.

### I1: Timestamps × Voice score on `recent_turns`

The temporal pattern across recent turns is reliable **only to the degree
each turn was confidently the user.**

- A "Yeah" 3 seconds after AI question, voice_band=CONFIDENT → strong
  evidence of a direct reply to AI.
- A "Yeah" 3 seconds after AI question, voice_band=AMBIGUOUS → could be
  the user or someone nearby; weight the temporal pattern lower.
- A burst of 5 utterances within 8 seconds, all voice_band=CONFIDENT →
  single user thought continued.
- A burst of 5 utterances within 8 seconds, mixed voice_bands → likely
  a multi-speaker exchange (gym partner), not single-user flow.

**Prompt rule:** "When using `recent_turns` to detect temporal patterns
(continuation, fresh thought, clustering), weight each turn's contribution
to the pattern by its `voice_band`: CONFIDENT turns are reliable,
AMBIGUOUS/NOT_USER turns are discounted."

### I2: `routine_exercises` × `current_exercise`

A mentioned exercise that isn't `current_exercise` but IS in
`routine_exercises` is fundamentally different from one that isn't in
either.

- Mentioned, IS current → reinforcement.
- Mentioned, IS in routine but not current → could be reference, future, or
  switch — disambiguate via context.
- Mentioned, NOT in routine, phonetically close to current → mishearing of
  current.
- Mentioned, NOT in routine, phonetically distant from any routine exercise
  → legitimate non-routine exercise mention (user adding off-script).

**Prompt rule:** "When the utterance mentions an exercise name, first check
if it's in `routine_exercises`. Apply the phonetic-similarity logic from
field 10's consumption rule based on the result."

### I3: `ai_last_message` × `awaiting_clarification`

When `awaiting_clarification` is set, the AI's last message IS the
clarification question. The two reinforce each other: short user utterances
should be interpreted as answers to that specific question.

**Prompt rule:** "When `awaiting_clarification != (none)`, treat the AI's
last message as the open question and the current user utterance as its
answer."

### I4: `time_into_session_minutes` × `workout_mode`

Session arc differs by mode:
- ASSIST: defined arc (warmup → working sets → cooldown), driven by
  routine progression.
- AMBIENT: open-ended; arc-priors are weaker.

**Prompt rule:** "Use `time_into_session_minutes` as a soft prior on what
kind of utterance to expect, modulated by `workout_mode`."

### I5: `utterance_turn_state` × every field

MID_SENTENCE_TIMEOUT means the utterance is fragmented. ALL downstream
interpretations should be applied with reduced confidence when this flag
is set.

**Prompt rule:** "When `utterance_turn_state == MID_SENTENCE_TIMEOUT`,
apply universal skepticism: lean toward lower-confidence routing,
prefer `ignore` for borderline cases to await more complete user input."

---

## Trapdoors — known poisoning risks

These are failure modes that emerge specifically from *misusing* context.
The prompt writer must explicitly defend against each.

### T1: Self-reinforcing classifier decisions

**Risk:** Including past classifier decisions as `classification` on
each turn in `recent_turns` lets the model see a routing trajectory.
But if a past decision was wrong, the model is more likely to repeat the
mistake in the current turn.

**Defense:** The prompt must explicitly state: *"Past classifications are
observational, not authoritative. The classifier was as fallible on those
turns as it is on this one. Re-evaluate the current utterance based on
its own content and the user's true intent, not on the inertia of past
routings."*

### T2: Temporal pattern overconfidence without voice signal

**Risk:** Adding timestamps to `recent_turns` is high-value, but a
temporal pattern composed of background-speech turns is misleading. If
the system can't tell which historical turns were truly the user, the
"this is a fresh thought" or "this continues the prior thread"
inferences become unreliable.

**Defense:** Pair timestamps with voice_band on each turn (Interaction
I1). State the modulation rule explicitly. In production this is mostly
handled — voice enrollment is required to ship. For dev (`voice_band=n/a`
case), the spec assumes degraded behavior.

### T3: Deterministic rules left to the LLM

**Risk:** The `NOT_USER → ignore` rule is fully deterministic. Letting
the LLM enforce it wastes an LLM call AND introduces a small failure
probability for a rule that should be 100% reliable.

**Defense:** Enforce NOT_USER hard-rejection in code (in
`batch_stt_adapter.py` or the engine's pre-classify path) before calling
the classifier LLM at all. The classifier should never see NOT_USER
utterances. This pulls the rule out of the prompt entirely.

### T4: Routine-list misinterpretation

**Risk:** Surfacing the full routine list could backfire — the model
might (a) treat every routine exercise as a candidate for any utterance
and over-rewrite STT, or (b) refuse to log exercises NOT in the routine
(blocking legitimate off-script additions).

**Defense:** The prompt rule (field 10's consumption rule) must be
explicit about WHEN to prefer the routine version (phonetic similarity
to current exercise) and WHEN to accept a non-routine exercise as
legitimate (no nearby match → user is going off-script).

### T5: Workout-state regression flagging fatigue

**Risk:** Detecting set-number regressions (issue #21) is valuable, but
flagging every potential regression as suspect creates clarification
fatigue. Users hate being asked "did you mean to restart set 1?" every
time they speak ambiguously.

**Defense:** The regression check must have a high bar:
- Only flag when the proposed change downgrades a set from "done with
  count" → "in progress" or "not started" AND the previous count was
  non-zero.
- Don't flag when the regression is supported by an explicit user
  statement ("I want to redo set 1").

### T6: Time-arc prior overpowering content

**Risk:** Using `time_into_session_minutes` as a routing prior could
make the classifier refuse to log workout data in the first 2 minutes
("it's pre-workout time, this isn't a logging context") or ignore
post-workout questions ("it's cooldown time, this can't be a real
question").

**Defense:** Time arc is a SOFT prior, not a hard rule. Always defer to
content. The prompt must say "use time as evidence when content is
ambiguous; never override clear content signal with time prior."

### T7: AI-last-message over-attribution

**Risk:** Short user utterances ("yes", "no", "what?") get interpreted
as answers to AI's last message. But the user might be talking to
someone nearby and saying "yes" to them. Without speaker gate this is
indistinguishable.

**Defense:** Cross-check with voice_band on the CURRENT utterance.
CONFIDENT short reply + recent AI question → likely answer to AI.
AMBIGUOUS short reply + recent AI question → maybe answer, maybe side
conversation. In production (with enrollment) this defense holds. For
dev it's a known limitation.

---

## What this spec does NOT include

Things considered and explicitly rejected, with reason:

| Excluded context           | Reason                                                                                |
|----------------------------|---------------------------------------------------------------------------------------|
| Active timer / activity timer state | Belongs in StateUpdater context, not classifier. Both timer and non-timer utterances route the same way. |
| User profile signals       | Marginal value. Not load-bearing for the observed failures.                            |
| Speech rate / pacing metadata | Too noisy a signal. Inconsistent value across users.                                  |
| Pre-workout question state (which queued questions are still pending) | Already covered for in-call clarifications via `awaiting_clarification`. The pre-workout phase has its own flow. |
| STT n-best alternatives    | Redundant with `routine_exercises` for the #19 case. Skip unless we re-evaluate later. |
| STT word-level confidence  | Marginal value. Skip unless evidence emerges that it's needed.                         |
| Pre-LLM speaker-gate filtering of NOT_USER | THIS DOES NEED TO HAPPEN — but in code, not in the classifier context. See Trapdoor T3. |

---

## Open questions for the prompt-writing phase

These were not resolved in the context discussion and will need to be
decided when the prompt is written:

1. **Window size for `recent_turns`:** Currently 3, likely should be larger.
   Time-bounded (last 60s) or count-bounded (last 5-7 turns)? Hybrid?
2. **Format of context surfacing:** Structured (JSON-like fields with
   labels) vs prose vs hybrid. This is the "decided route" question. Will
   be settled during prompt drafting.
3. **Voice band rule wording for AMBIGUOUS:** How aggressive should the
   tightening be? Current prompt says "AMBIGUOUS + unrelated content →
   ignore"; the new prompt should make the boundary precise.
4. **Phonetic similarity threshold for routine matching:** ≤ 2 char edits?
   ≤ 30% word length? Specific rule TBD during prompt writing.
5. **Frustration-marker detection for `awaiting_clarification` escape:**
   What exactly counts as "frustration"? Need to enumerate.

---

## Next step

Once this spec is reviewed, the next document is
`docs/prompting/CLASSIFIER_PROMPT_v2.md` — the actual prompt design, written
against this context contract, following the structure prescribed in
`PROMPT_ENGINEERING.md` for Shape 2 (Classification / Routing).
