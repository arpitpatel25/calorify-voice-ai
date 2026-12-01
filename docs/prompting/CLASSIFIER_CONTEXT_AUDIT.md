# Classifier Context Audit

A focused analysis of what context the workout classifier (`TurnClassifier` in
`calorify/voice/workout/classifier.py`) currently receives, what it's missing,
and the underlying principle that context — not prompt structure, not model
choice — is the highest-leverage lever for classifier quality.

This document was created after observing recurring classification failures
in production calls (issues #19, #20, #21, #22 in `discovered-issues.md`)
and tracing each failure back to information the model could not see at
classification time.

---

## The underlying principle

**Context engineering is the leverage point. Everything else is incremental.**

The ordering of impact, from highest to lowest:

1. **Context** — what information the model can see when classifying. Determines
   the *ceiling* of possible correctness. The classifier cannot route correctly
   on information it doesn't have, no matter how well-structured the prompt.
2. **Prompt structure** — how the model reasons over the context it has. Determines
   how close to that ceiling you get in practice. See
   `docs/prompting/PROMPT_ENGINEERING.md`.
3. **Model choice** — raises the ceiling marginally. Mostly helps with edge cases.
4. **Fine-tuning** — only valuable if the model has the right context AND the
   right structure but consistently makes the same mistake. Premature for our
   current state.
5. **RL / reward models** — useful only after fine-tuning plateaus. Years away.

A well-contextualized prompt with a small model often beats a poorly-
contextualized prompt with a frontier model. Garbage in, garbage out is a
real constraint, not a slogan.

**Reading classifier reasoning strings from production failures confirms this**:
in issue #22, the classifier's own reasoning correctly identified utterances
as "unrelated to workout data" / "no workout data present" — and routed them
to `needs_llm` anyway because the routing context (rules) was wrong AND the
input context was thin. The model was *capable* of seeing the issue; it just
couldn't act on it.

---

## Currently surfaced context (as of 2026-05-11)

The classifier prompt template includes **8 fields plus the utterance itself**,
populated at runtime in `TurnClassifier.classify()`:

| # | Field                          | Type / value                                           | Source                                                              |
|---|--------------------------------|--------------------------------------------------------|---------------------------------------------------------------------|
| 1 | `utterance`                    | The user's transcribed text                            | STT output (passed as the user message, not templated)              |
| 2 | `voice_band`                   | `CONFIDENT` / `AMBIGUOUS` / `NOT_USER` / `n/a`         | Derived from `voice_score`                                          |
| 3 | `voice_score`                  | ECAPA cosine value (e.g. `0.72`) or `n/a`              | Speaker-gate output. **Currently `n/a` for most users** (issue #18) |
| 4 | `recent_turns`                 | Last 3 turns formatted as "speaker: text"              | Engine's `_history[-3:]`                                            |
| 5 | `current_exercise`             | Free-text name of the active exercise                  | StateUpdater's `_current_exercise_text` (parsed for the name)       |
| 6 | `exercise_progress`            | Free-text describing position in the current exercise  | The full `_current_exercise_text` block                             |
| 7 | `workout_mode`                 | `assist` or `ambient`                                  | `WorkoutState.workout_mode`                                         |
| 8 | `awaiting_clarification`       | `(none)` or structured summary of open clarification   | StateUpdater's open clarification context                           |

Plus one **vestigial parameter** in the function signature that is never
templated into the prompt (issue #15):

| 9 | `last_ai_message`              | The AI's most recent utterance                         | **DEAD** — passed but never used                                    |

---

## Context the classifier is missing

Organized by cost-to-add and impact. Each item is either available in the
engine right now (Tier 1) or available upstream in the pipeline (Tier 2) or
requires new infrastructure (Tier 3).

### Tier 1 — Cheap additions (already available in engine, just not wired)

| Context                                  | Source                                                              | What it prevents                                                                                                                                                |
|------------------------------------------|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Full routine list** (all exercise names + targets) | `self._routine_text` on engine                       | Issue #19 (Bench/French). Classifier could check "is 'French Press' even in this routine? No → likely STT mishearing of Bench Press."                            |
| **AI's last message**                    | Already in classifier signature as `last_ai_message`; just never templated (issue #15) | Single-word utterances ("Yes" / "No" / "What?") become disambiguable. Was AI mid-question?                                                                       |
| **Active timer + activity timer state**  | `self._workout_state.active_timer`, `active_activity_timer`         | "Cancel that" routes correctly when a timer is running vs not. "Done" alone disambiguates between "done with set" and "stop the stopwatch."                       |
| **Timestamps on `recent_turns`**         | Already in `_history` entries (we just don't render them)            | Issue #14. "Yeah" said 2s after AI question vs 60s later are different utterances.                                                                                |
| **Recent classifier decisions** (last 3-5 with their reasoning) | Engine's `_history` has `classification` field  | Lets the classifier see consecutive-off-topic stretches. "I just routed 'I'll call you back' as ignore — this new utterance continues that pattern."             |
| **Conversation summary** (running)       | `self._conversation_summary` exists; already passed to Responder    | Captures broader signal like "user has been rambling on shoes for the last 30 seconds" — useful priors for routing the next utterance.                            |

**All six are existing engine state.** Wiring them in is roughly 10-30 lines per item. No new infrastructure required.

### Tier 2 — Medium-cost additions (need light upstream surfacing)

| Context                                            | Source                                                              | What it prevents                                                                                                                                                |
|----------------------------------------------------|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **STT alternative transcripts (n-best)**           | Deepgram returns `alternatives[]`; we discard everything except `[0]` (`calorify/voice/pipeline/adapters/deepgram_stt.py:175`) | Issue #19 directly. If `[0]="French Press"` and `[1]="Bench Press"`, classifier can see the alt and reason "the routine has Bench, the alt matches the routine — STT may have misheard."     |
| **STT word-level confidence**                      | Deepgram returns per-word scores; we ignore them                    | Flags low-confidence words for the classifier to be skeptical of. "Started **the 30 set**" (low confidence on "30") tells the classifier the number is suspect.                            |
| **STT utterance metadata** (duration, was-trimmed, was-batched-from-multiple-fragments) | `batch_stt_adapter` knows this | "Was this a long continuous batch (sustained speech) or a short fragment?" Distinguishes deliberate logging from mid-sentence ramble.                                                       |
| **VAD / turn-detector signal** (was this turn split, was there a hesitation pattern, MID_SENTENCE vs DONE history) | `turn_detector` component has this | Distinguishes "user paused naturally" from "system cut them off." Different routing implications for short utterances.                                                                       |
| **Pre-workout question state** (which questions are still pending, last asked) | `question_tracker` component has this | Lets the classifier reason: "AI just asked Q3, this short utterance is likely an answer, not a workout signal."                                                                              |

**These need light upstream changes** — pass through one or two more fields
from STT/VAD/question-tracker into the classifier call site. Roughly 30-50
lines per item including the upstream surfacing.

### Tier 3 — Heavier additions (need new infrastructure or modeling)

| Context                                            | Why it would help                                                                                                                                                |
|----------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Audio energy / SNR per utterance**               | Quiet utterance + ambient noise = likely side-conversation. Loud and clear = likely directed at AI. Currently invisible to classifier.                            |
| **User profile signals** (`training_experience`, `tone_preference`, `asks_follow_up_questions`) | Already on User doc but not in classifier prompt. Different users have different default speech patterns.                                                          |
| **Cross-call learning** ("This user tends to mutter about X mid-set") | Long-term but high-value. Would need a per-user calibration record over many sessions.                                                                            |
| **Raw speaker-id score even when below gate threshold** | Currently when gate=disabled we send `n/a`. Could send raw score anyway as a soft signal.                                                                          |
| **Topic similarity score** (cosine of utterance embedding vs workout-vocabulary embedding) | Pre-LLM topic check — fast, deterministic, could be a hard gate for off-topic content *before* the classifier even runs.                                            |

**These need real engineering investment** — embedding pipelines, calibration
infrastructure, or product-level changes.

---

## Mapping context gaps to observed production failures

Each observed failure maps to specific missing context. This is not coincidence
— it's how we identified the gaps.

| Issue | Failure                                                              | Context gap that caused it                                                                                                |
|-------|----------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------|
| #19   | "Bench Press" misheard as "French Press" → 65s clarification loop    | No full routine list; no STT n-best alternatives                                                                          |
| #20   | Clarification loop never exits despite user frustration              | No `ask_count` exposed with temporal/frustration signal; no AI-last-message context                                       |
| #21   | Set-number rollback erases prior data                                | No recent classifier decisions; no state-mutation history                                                                 |
| #22   | Off-topic questions routed to `needs_llm`                            | No conversation summary; no AI-last-message; no temporal context for "is this a fresh side-conversation thread?"          |

In every case, the classifier was running on incomplete information. The
prompt's rules may have been correct given the context — they just couldn't
fire correctly because the context was missing the relevant signal.

---

## Recommended path forward

Treat **context expansion** and **prompt restructure** as a single piece of
work, not two:

1. **Phase 1** — Wire all Tier 1 additions (~1 day). These alone could fix half
   the observed bugs.
2. **Phase 2** — Rewrite the classifier prompt around the expanded context,
   following `docs/prompting/PROMPT_ENGINEERING.md` (~1 day).
3. **Phase 3** — Wire Tier 2 (STT alternatives, confidence, question state)
   (~2-3 days).
4. **Phase 4** — Evaluate. Only after Tier 1+2 plus the structural rewrite ship
   do we consider Tier 3 / model changes / fine-tuning.

The temptation will be to "just rewrite the prompt" — that fixes structure but
leaves the model blind to information it could be using. The temptation will
also be to "just add a rule for off-topic questions" — that fixes one issue
out of many. The bundle (Tier 1 context + structural rewrite) is the
minimum viable improvement.

---

## How this applies to other prompts

The classifier is the worked example, but the same audit applies to every LLM
call in this codebase:

- **StateUpdater** (`calorify/voice/workout/state_updater.py`) — currently
  receives 8 context fields (utterance, current/finished/pending text,
  routine, recent_turns, voice_score, awaiting_clarification). Same audit
  could surface gaps.
- **Responder** (`calorify/voice/workout/responder.py`) — currently receives
  workout_state_text, conversation_summary, routine_text, user_context,
  recent_turns, voice_score, workout_mode. Audit recommended.
- **Post-conversation extractor** (`calorify/pipeline/event_storage.py`) —
  receives the transcript and workout_state_text. Could benefit from
  recent_classifier_decisions and per-turn classification labels.
- **Pre-conversation context generator** — receives user memories. Audit
  could examine completeness of those memories.

When auditing any prompt:
1. List every field the prompt template references.
2. List every signal that exists in the engine / pipeline / database that
   could be relevant.
3. Categorize the gap by tier (cheap / medium / heavier).
4. Map known production failures to specific missing context to justify the
   priority order.

This is the same shape of analysis that produced the table above for the
classifier.
