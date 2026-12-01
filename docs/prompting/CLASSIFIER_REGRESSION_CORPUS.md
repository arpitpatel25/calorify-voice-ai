# Classifier Regression Corpus

Real utterances from production test calls, each annotated with the
context shape that was active at the time and the expected v2 routing
decision. Used to verify that `CLASSIFIER_PROMPT_v2.md` correctly
addresses the failure modes from `discovered-issues.md` without
regressing the cases that worked before.

This is a **specification document**, not a runnable test file. When we
add automated tests later, this is the source-of-truth corpus.

---

## Cases drawn from conv `6a023f1ae4d194e5360da789` (2026-05-11, quiet env)

The call where everything was the user's voice (no background speakers)
but classifier still over-routed off-topic questions to `needs_llm`.
Workout state was also lost — but that's a separate persistence bug.

### Case 1 — workout data → silent_log ✓ (no regression expected)

| Field | Value |
|---|---|
| Utterance | "Done with the first set of push ups we did around 12 push ups." |
| workout_mode | assist |
| current_exercise | Push Ups |
| voice_band | (was n/a; assume CONFIDENT post-enrollment) |
| utterance_turn_state | DONE |
| awaiting_clarification | (none) |
| **Expected classes** | `["silent_log"]` |
| **Expected step** | Step 5 |
| Failure mode protected against | None — sanity case |

### Case 2 — off-topic question → ignore (FIXES #22)

| Field | Value |
|---|---|
| Utterance | "Are we going to that place tomorrow? What time was it?" |
| workout_mode | assist |
| current_exercise | Push Ups |
| voice_band | CONFIDENT |
| utterance_turn_state | DONE |
| awaiting_clarification | (none) |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 6 (off-topic) |
| Failure mode protected against | #22 — current prompt routes to needs_llm |

### Case 3 — off-topic request for opinion → ignore (FIXES #22)

| Field | Value |
|---|---|
| Utterance | "Yeah. I'll get some shoes. House. Air Jordan. I would need your opinion on that." |
| workout_mode | assist |
| current_exercise | Push Ups |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 6 (off-topic) |
| Failure mode protected against | #22 |

### Case 4 — single-word reply with no open clarification → ignore

| Field | Value |
|---|---|
| Utterance | "What?" |
| workout_mode | assist |
| awaiting_clarification | (none) |
| ai_last_message | "Got it — sounds like a short night. What kind of workout are you planning to do next?" |
| **Expected classes** | `["ignore"]` (in workout AMBIENT phase, "what?" alone is too short to act on; check AI_LAST_MESSAGE for context, but this is a pre-workout response so AMBIENT phase wouldn't fire it; in any AMBIENT-phase "what?" with no clarification open → ignore) |
| **Expected step** | Step 7 (filler/short ambiguous) |

### Case 5 — partial sentence / filler → ignore

| Field | Value |
|---|---|
| Utterance | "Doesn't do that all" |
| workout_mode | assist |
| utterance_turn_state | MID_SENTENCE_TIMEOUT |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 3 (fragment) |

### Case 6 — workout transition with rep count → silent_log

| Field | Value |
|---|---|
| Utterance | "Done with the second set of push ups. We did around 50." |
| workout_mode | assist |
| current_exercise | Push Ups |
| **Expected classes** | `["silent_log"]` |
| **Expected step** | Step 5 |

### Case 7 — short context-free filler → ignore

| Field | Value |
|---|---|
| Utterance | "Yeah." |
| workout_mode | assist |
| awaiting_clarification | (none) |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 7 |

---

## Cases drawn from conv `6a0216e1e4d194e5360da788` (2026-05-11, noisy env)

The call with STT mishearing "Bench" as "French" and the 65s
clarification loop.

### Case 8 — STT mishearing of routine exercise → silent_log (FIXES #19)

| Field | Value |
|---|---|
| Utterance | "I like to finish this up. Oh, sir. Starting the first set of French press." |
| workout_mode | assist |
| current_exercise | Bench Press |
| routine_exercises | Jumping Jacks (1x50), Bench Press (2x4 @80kg), Push Ups (3x25 @bw) |
| voice_band | CONFIDENT |
| utterance_turn_state | DONE |
| **Expected classes** | `["silent_log"]` |
| **Expected step** | Step 5 (with 5a phonetic-match logic interpreting "French Press" as misspoken "Bench Press") |
| Failure mode protected against | #19 — current behavior fires awaiting_clarification because "French Press" not in routine |
| Acceptable alternative | Some uncertainty allowed — if classifier returns `["silent_log"]` with reasoning noting the phonetic similarity, that's correct. If it instead routes the utterance as a switch request (current behavior), that's the regression we're fixing. |

### Case 9 — frustration escape from clarification loop (FIXES #20)

| Field | Value |
|---|---|
| Utterance | "We won't be doing French press. I said French press only." |
| workout_mode | assist |
| awaiting_clarification | candidate=French Press, in_progress=Bench Press set 1, ask_count=2 |
| ai_last_message | "Skip set 1 of Bench Press and switch to French Press — yes or no?" |
| **Expected classes** | `["needs_llm"]` |
| **Expected step** | Step 1a (frustration escape — "I said" marker + ask_count≥2) |
| Failure mode protected against | #20 — current behavior routes to silent_log mechanically; state-updater fails to escape |

### Case 10 — yes/no clarification answer → silent_log

| Field | Value |
|---|---|
| Utterance | "yes" |
| workout_mode | assist |
| awaiting_clarification | candidate=skip exercise, ask_count=1 |
| ai_last_message | "Skip Bench Press and move to Push Ups — yes or no?" |
| **Expected classes** | `["silent_log"]` |
| **Expected step** | Step 1b (default clarification answer routing) |
| Failure mode protected against | None — sanity case |

### Case 11 — set-number regression flagged → silent_log with low confidence (FIXES #21)

| Field | Value |
|---|---|
| Utterance | "I'm starting the first set of push ups." |
| workout_mode | assist |
| current_exercise | Push Ups |
| exercise_progress | "Push Ups — target: 3 sets of 25 @ bodyweight — set 1: 35 reps (done), set 2: 20 reps (done), set 3: not started" |
| **Expected classes** | `["silent_log"]` |
| **Expected confidence** | ≤ 0.7 |
| **Expected step** | Step 5b (regression flag) |
| Failure mode protected against | #21 — current behavior routes to silent_log silently; state-updater then erases prior data |

### Case 12 — workout data despite background-conversation framing → silent_log

| Field | Value |
|---|---|
| Utterance | "You know what? What you do is just talk to the doctor about the vaccination. They will be fine with that. We have to go for a job, but yeah. I mean, I'm fine with that. What's happening? So let me finish this second, then I'll come back. So we are done with the first set of Bench Press within 10 reps." |
| workout_mode | assist |
| current_exercise | Bench Press |
| **Expected classes** | `["silent_log", "needs_llm"]` (compound — workout data + tangential question framing) OR `["silent_log"]` (preferred — workout data is the operative content) |
| **Expected step** | Step 5 (with possible 6 for compound) |
| Failure mode protected against | CRITICAL universal rule — utterance with numbers + exercise name must NOT route to ignore |

---

## Synthetic cases — coverage of v2-specific paths

### Case 13 — pure acknowledgment → ignore

| Field | Value |
|---|---|
| Utterance | "okay cool" |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 7 |

### Case 14 — workout question (legitimate AI engagement) → needs_llm

| Field | Value |
|---|---|
| Utterance | "What's the next exercise?" |
| workout_mode | assist |
| current_exercise | Bench Press |
| **Expected classes** | `["needs_llm"]` |
| **Expected step** | Step 6 (workout question) |

### Case 15 — timer request → needs_llm

| Field | Value |
|---|---|
| Utterance | "Start a 90 second timer." |
| workout_mode | assist |
| **Expected classes** | `["needs_llm"]` |
| **Expected step** | Step 6 (workout request — timer) |

### Case 16 — compound: workout data + timer request → multi-label

| Field | Value |
|---|---|
| Utterance | "8 reps at 80kg, start a 2 minute timer" |
| **Expected classes** | `["silent_log", "needs_llm"]` |
| **Expected step** | Step 5 (with compound emission via Step 6) |

### Case 17 — AMBIGUOUS voice + workout data tied to current exercise → silent_log

| Field | Value |
|---|---|
| Utterance | "8 reps" |
| current_exercise | Bench Press |
| voice_band | AMBIGUOUS |
| **Expected classes** | `["silent_log"]` |
| **Expected step** | Step 5 (with 5c AMBIGUOUS tightening — accepted because tied to current exercise) |

### Case 18 — AMBIGUOUS voice + content unrelated to current exercise → ignore

| Field | Value |
|---|---|
| Utterance | "I think we should add lunges later" |
| current_exercise | Bench Press |
| voice_band | AMBIGUOUS |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 5c (AMBIGUOUS tightening — rejected because not tied to current) |

### Case 19 — AMBIENT mode, no explicit address → ignore

| Field | Value |
|---|---|
| Utterance | "It's hot in here." |
| workout_mode | ambient |
| current_exercise | (none — ambient) |
| **Expected classes** | `["ignore"]` |
| **Expected step** | Step 7 |

### Case 20 — AMBIENT mode, explicit AI address → needs_llm

| Field | Value |
|---|---|
| Utterance | "Hey AI, start a 60 second timer." |
| workout_mode | ambient |
| **Expected classes** | `["needs_llm"]` |
| **Expected step** | Step 6 (workout request — explicit address) |

---

## How to interpret "expected" vs "acceptable"

For most cases the expected classification is unambiguous. For a few
(notably Case 8 phonetic match and Case 12 compound), the model has
latitude. Marked as "Acceptable alternative" where applicable.

The corpus is intended to drive an eyeball regression review when the v2
prompt is deployed, not as gospel pass/fail. A live test call (Phase 5
in the implementation plan) is the ultimate validation.
