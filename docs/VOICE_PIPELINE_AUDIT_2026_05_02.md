# Voice Pipeline Audit — 2026-05-02

Refresh of the voice framework audit after PR #108 (event-based architecture), PR #109 (timer system), and PR #110 (soft-reject low-voice utterances). Produced by 5 parallel exploration agents covering input layer, mode flows, models, and prompts.

Replaces `docs/VOICE_PIPELINE_AUDIT_2026_05_01.md` — see Diff section at the end for what's resolved, what's new, and what remains.

## Executive Summary

The voice framework is in **better shape than the prior audit** thanks to PR #108 / #109 / #110:
- Beep-in-audio races are gone — UIEventEmitter delivers structured JSON UI events instead of TTS-generated PCM beeps
- Timer system is properly LLM-structured-output driven (state-updater fields + engine execution); activity timers and auto-rest both fire correctly
- Speaker gate is soft-reject (PR #110): all utterances reach the LLMs with their `voice_score`, and a `NOT_USER` band ensures `< 0.3` always classifies as ignore — context continuity preserved

Remaining issues are **smaller but real**:
1. **Stale tool references in responder prompts** — `start_stopwatch` / `stop_stopwatch` were removed in #109 but the responder's SILENT_LOG_PROMPT and CONVERSATION_PROMPT still mention them. LLM may try to emit them.
2. **`voice_score` doesn't reach the responder or state-updater** (still). PR #107 is open and would fix this; needs to merge.
3. **CONVERSATION_PROMPT (responder) is mode-blind** — generic "concise workout assistant" regardless of ambient vs assist.
4. **Two suspicious dated model IDs** (`gpt-5.4-mini-2026-03-17`, `gpt-4.1-2025-04-14`) still need account verification.
5. **`skipped_exercise` not surfaced from state-updater** — UIEventEmitter has the slot for it but the LLM never emits it, so `exercise.skipped` events never fire.

## 1. Architecture Diagram

```
                    Mic → AudioReceived
                            │
                            ▼
                    BatchSTTAdapter
                    • Local Silero VAD (32ms / threshold 0.5)
                    • Pre-roll 2s buffer
                    • Silence monitor → fire batch @ 400ms
                    • Speaker gate: VAD-trim + peak-norm + top-K ECAPA
                    • SOFT-REJECT (PR #110): always forward voice_score
                            │
                            │ STTCommitEvent(text, voice_score)
                            ▼
                    TurnDetector (Groq llama-3.3-70b)
                    • 4-state grammar prompt
                    • Forwards voice_score to TurnComplete
                            │
                            │ TurnCompleteEvent(text, voice_score)
                            │
       ┌────────────────────┼────────────────────┐
       ▼                                         ▼
 STANDARD MODE                              WORKOUT MODE
 LLMHandlerComponent                        WorkoutEngine
 (OpenAI gpt-5.4-mini)                              │
 • voice_score < 0.3 →                              ▼
   skip LLM, record in                       TurnClassifier
   history (PR #110)                         (Cerebras gpt-oss-120b strict)
 • Else: 6-layer prompt                      • CONFIDENT / AMBIGUOUS / NOT_USER bands
   builder + tools                                  │
                                            ┌──────┴──────┐
                                            ▼             ▼
                                      silent_log     needs_llm
                                            │             │
                                            ▼             ▼
                                  WorkoutStateUpdater   WorkoutResponder
                                  (OpenAI gpt-4.1)      (Cerebras gpt-oss-120b
                                  + activity_timer       reasoning=low)
                                  + auto_rest fields           │
                                            │             │
                                            ▼             │
                                  WorkoutEngine diff       │
                                  • Snapshot before/after  │
                                  • Detect: exercise change,
                                    set_logged, block change,
                                    activity timer start/stop,
                                    auto-rest fire/skip
                                            │             │
                                            ▼             │
                                  Publish internal event  │
                                  • WorkoutStateChanged   │
                                  • PhaseChanged          │
                                  • ActivityTimerStarted/Stopped
                                  • TimerStarted/Alert    │
                                  • WorkoutError          │
                                            │             │
                                            ▼             │
                                  UIEventEmitter          │
                                  • Subscribes to all     │
                                  • Maps to {category:    │
                                    "ui", type, payload}  │
                                  • Speech table per      │
                                    event × mode          │
                                            │             │
                                            └─────┬───────┘
                                                  │
                                                  ▼
                                            ws_server WS frame
                                            • binary audio = TTS PCM
                                            • JSON {category, type, payload}
                                              for ui + infra events
                            │
                            ▼
                    TTSAdapterComponent (Cartesia)
```

## 2. Component Reference Table

| Component | File | Role | LLM | Provider |
|-----------|------|------|-----|----------|
| BatchSTTAdapter | `voice/pipeline/components/batch_stt_adapter.py` | VAD + pre-roll + batch STT + soft-reject gate | (STT not LLM) | ElevenLabs / Deepgram / Cartesia |
| LocalVAD | `voice/pipeline/utils/local_vad.py` | Silero pre-filter | Silero v3.1 | local |
| SpeakerVerifier | `voice/speaker_id/verifier.py` | ECAPA top-K + VAD-trim + peak-norm | ECAPA-TDNN | local |
| TurnDetector | `voice/pipeline/components/turn_detector.py` | 4-state grammar | `llama-3.3-70b-versatile` | Groq |
| Speculation | `voice/pipeline/components/speculation.py` | LLM pre-fetch @ 200ms | (delegates) | — |
| BargeIn | `voice/pipeline/components/barge_in.py` | TTS-bytes + 1.5s grace | (no LLM) | local |
| LLMHandler (standard) | `voice/pipeline/components/llm_handler.py` | Reply + tools | `gpt-5.4-mini-2026-03-17` ⚠ | OpenAI |
| QuestionTracker | `voice/pipeline/components/question_tracker.py` | Background coverage | `gpt-4o-mini` (legacy core.llm) | OpenAI |
| TurnClassifier | `voice/workout/classifier.py` | silent_log/needs_llm/ignore + voice band | `gpt-oss-120b` strict | Cerebras |
| WorkoutResponder | `voice/workout/responder.py` | Reply + flat state + service actions | `gpt-oss-120b` effort=low | Cerebras |
| WorkoutStateUpdater | `voice/workout/state_updater.py` | 3 buffers + activity_timer + auto_rest | `gpt-4.1-2025-04-14` ⚠ | OpenAI |
| WorkoutEngine | `voice/workout/engine.py` | Orchestrator + diff → state events | (orchestrator) | — |
| TimerServiceComponent | `voice/pipeline/components/timer_service.py` | Rest timers + alerts | (no LLM) | local |
| **UIEventEmitter** ✨ | `voice/pipeline/components/ui_event_emitter.py` | Internal events → JSON UI envelopes + speech table | (no LLM) | — |
| TTSAdapter | `voice/pipeline/components/tts_adapter.py` | Streaming TTS | Cartesia Sonic 3 | Cartesia |
| prompt_builder | `voice/prompt_builder.py` | 6-layer system prompt assembler (standard mode) | (no LLM) | — |

⚠ = dated model IDs; need account-side verification (see Issue I-04).

## 3. Per-Mode Walkthroughs

### 3.1 Standard mode (chit-chat)

Simple linear flow. Single LLM (gpt-5.4-mini) handles every turn. System prompt assembled per-turn from:
- L1 base personality (warm, casual, 1-2 sentences)
- L2 standard-mode behavior (let user talk, ask uncovered topics one at a time)
- L3 user context (name, tz, time-of-day, tone)
- L5 tools (passed via OpenAI tools API)
- L6 question tracking (pending/covered)

PR #110 added a soft-reject path: if `event.voice_score < 0.3`, skip LLM call, record utterance with `[NOT_USER voice_score=...]` prefix in message history. Next genuine user turn sees a continuous timeline.

Audio frames stay binary (`send_bytes`), not enveloped — the new `{category, type, payload}` envelope only wraps JSON events. (This is correct but worth documenting in EVENT_BASED_ARCHITECTURE.md.)

### 3.2 Workout assist mode (routine selected, AI is a coach)

Three LLM calls per turn at most:
1. **Classifier** — Cerebras gpt-oss-120b, ~250–350ms, strict JSON. Routes silent_log / needs_llm / ignore using mode rules + voice band.
2. **State updater** (silent_log) — OpenAI gpt-4.1, ~250–400ms. Updates three text buffers + activity_timer + auto_rest fields.
3. **Responder** (needs_llm) — Cerebras gpt-oss-120b reasoning=low, ~300–500ms. Generates spoken reply + flat state + service actions (timers).

Engine post-processing diffs old/new state, publishes `WorkoutStateChangedEvent` with the diff. `UIEventEmitter` translates that to UI events (`exercise.changed`, `set.logged`, `block.changed`, `exercise.skipped`).

**Activity timers**: state updater sets `start_activity_timer=true` + `activity_timer_name`. Engine creates `ActivityTimerState` and publishes `ActivityTimerStartedEvent`. UI shows live counter. On exercise change or explicit "done", engine auto-stops and announces duration ("Plank: 42 seconds.") in both modes.

**Auto-rest**: after a `set_logged` event, if `state.auto_rest_seconds > 0` and not skipped, engine publishes a synthetic `ToolResultEvent(tool_name="start_timer")` that the TimerServiceComponent picks up. Silent UI events (`timer.rest_started/warning/done`) — no spoken alerts.

### 3.3 Workout ambient mode (no routine, passive logger)

Same three components but:
- **Classifier**: stricter rules (only unmistakable data, only "hey/ai" address triggers needs_llm)
- **No transition speech** (`exercise.changed` UI event is silent in ambient)
- **No block transitions** (no routine)
- **No `skipped_exercise`** — but state-updater never emits this field anyway (Issue I-05)

### 3.4 Walkthrough — same utterance, different mode

| Utterance | Assist | Ambient |
|-----------|--------|---------|
| "8 reps at 80 kilos" | classifier→silent_log; state-updater logs set; engine emits `set.logged` (silent UI); auto-rest fires if configured | classifier→silent_log; state-updater logs set; emits `set.logged` (silent); no transition announcement |
| "what's next?" | classifier→needs_llm; responder speaks "Next: Overhead Press, 3 sets of 10" | classifier→ignore (no "hey/ai" prefix); recorded in history, AI silent |
| "hey, what's next" | classifier→needs_llm; responder speaks | classifier→needs_llm (explicit address); responder speaks |
| "starting plank" | silent_log; state-updater sets `start_activity_timer=true`; engine starts ActivityTimer; UI shows live counter, no speech | same |
| "done" (after plank) | engine stops ActivityTimer; announces "Plank: 42 seconds." | same announcement (both modes speak duration) |
| Mic echo of last AI turn | classifier rule → ignore | classifier rule → ignore |
| Voice cosine 0.18 + any text | gate forwards score; classifier sees NOT_USER band → always ignore; recorded in history | same |

## 4. Models Audit (consolidated)

| Role | Provider | Model | Verdict |
|------|----------|-------|---------|
| TURN_DETECTION | Groq | `llama-3.3-70b-versatile` | **KEEP — monitor**. Right speed, but 70B is overkill for 4-class grammar. Smaller variant would save ~3× cost. Re-evaluate if p95 > 250ms. |
| CONVERSATION (standard) | OpenAI | `gpt-5.4-mini-2026-03-17` | **VERIFY ID**. Dated identifier looks suspicious — confirm it resolves on the OpenAI account. Otherwise behavior is correct. |
| WORKOUT_CLASSIFIER | Cerebras | `gpt-oss-120b` (strict) | **KEEP**. Bench in PR #103 picked this; voice-band rules work cleanly. |
| WORKOUT_RESPONDER | Cerebras | `gpt-oss-120b` effort=low | **KEEP**. Confirm p95 < 800ms in production logs; if higher, drop reasoning_effort. |
| WORKOUT_STATE | OpenAI | `gpt-4.1-2025-04-14` | **VERIFY ID + EVALUATE**. Dated identifier; also possibly oversized for deterministic text mutation now that it has timer fields too. Test `gpt-4o-mini` as drop-in. |
| QUESTION_TRACKER | OpenAI | `gpt-4o-mini` (hardcoded via core.llm) | **KEEP + REFACTOR**. Right size; PR #107 (open) moves it to ModelSpec. Once that lands, also migrate to `voice/llm` async provider. |

**Per-turn cost estimate**: ~$0.0057/turn currently. Swapping `WORKOUT_STATE` to `gpt-4o-mini` saves ~$0.001/turn (~18%). Downsizing `TURN_DETECTION` to llama-3.1-8b would save another ~$0.0008/turn but isn't currently exposed by Groq.

**Multi-provider risk**: three providers (Cerebras / Groq / OpenAI), no fallback chain. If Cerebras is down, classifier + responder both fail and workout mode is broken.

## 5. Prompts Audit (consolidated)

### What's good
- **Layered system prompt** in `prompt_builder.py` is elegant and consistent
- **Layer 1 base personality** is the single source of truth for voice / tone / "no markdown" rules — every conversation-facing prompt inherits it
- **Classifier prompt** post #104/#107/#110 is well-organized — three clean voice bands, distinct ASSIST and AMBIENT rule blocks
- **State-updater prompt** post #109 cleanly added activity timer + auto-rest rules without conflicting with existing ones
- **Speech behavior table** for UI events is centralized in `UIEventEmitter` (single source, not scattered)

### Contradictions / gaps

| # | Issue | Severity |
|---|-------|----------|
| 1 | **Stale stopwatch references in responder prompts** — `responder.py` SILENT_LOG_PROMPT (line 177) says *"emit start_stopwatch/stop_stopwatch"* and CONVERSATION_PROMPT (line 228) says *"Available actions: ..., start_stopwatch, stop_stopwatch"*. Both tools were removed in PR #109 (state-updater handles activity timers via structured output now). LLM may try to emit them and fail silently. | **MEDIUM** |
| 2 | **`voice_score` doesn't reach responder/state-updater** — classifier bands utterances but downstream LLMs see no voice signal. AMBIGUOUS-routed gym-partner data still mutates state with full confidence. PR #107 (open) fixes this. | **HIGH** (until #107 merges) |
| 3 | **CONVERSATION_PROMPT is mode-blind** — generic "concise workout assistant" regardless of ambient/assist. The mode-aware Layer 2 prompts (`prompts.py`) are only injected into the *standard* pipeline's LLMHandler. | **MEDIUM** |
| 4 | **State-updater never surfaces `skipped_exercise`** — UIEventEmitter has logic for `exercise.skipped` events but the WorkoutStateUpdate schema has no `skipped_exercise` field. So skips are invisible to UI. | **MEDIUM** |
| 5 | **Activity timer announcement edge case** — `_format_activity_duration` says *"1 seconds"* in mixed minute+second case. Cosmetic. | **LOW** |

## 6. Top 10 Issues — Ranked

### HIGH severity

**I-01. Stale stopwatch references in responder prompts**
- **Files**: `voice/workout/responder.py` lines 177 (SILENT_LOG_PROMPT) and 228 (CONVERSATION_PROMPT)
- **Impact**: LLM may emit `start_stopwatch`/`stop_stopwatch` actions that no longer exist; engine ignores them and the user gets no timer
- **Fix**: Replace with note that activity timers are auto-managed via state-updater structured output

**I-02. `voice_score` doesn't reach responder + state-updater**
- **Files**: `voice/workout/state_updater.py` and `voice/workout/responder.py` `process_utterance` / `process_conversation` signatures
- **Impact**: AMBIGUOUS-routed gym-partner / podcast data mutates state without caution
- **Fix**: PR #107 (open) does this. Merge it.

**I-03. WorkoutResponder CONVERSATION_PROMPT is mode-blind**
- **File**: `voice/workout/responder.py` (CONVERSATION_PROMPT, lines 186-232)
- **Impact**: Same generic prompt fires in ambient and assist; assist mode loses opportunity for coach-flavored responses
- **Fix**: Inject the appropriate Layer 2 (`prompts.LAYER_2_WORKOUT_AMBIENT` vs `LAYER_2_WORKOUT_ASSIST_AMBIENT`) into the responder system prompt

### MEDIUM severity

**I-04. Verify dated OpenAI model IDs**
- **Files**: `core/config.py` defaults (`gpt-5.4-mini-2026-03-17`, `gpt-4.1-2025-04-14`)
- **Impact**: If the IDs don't resolve on the account, OpenAI silently substitutes a fallback
- **Fix**: Run `openai api models.list` against the account; replace any unsupported IDs

**I-05. State-updater never surfaces `skipped_exercise`**
- **File**: `voice/workout/state_updater.py` — WorkoutStateUpdate schema has no `skipped_exercise` field
- **Impact**: User says "skip cable flies" → state-updater moves the exercise to `(skipped)` in the pending block but the engine has no signal to fire `exercise.skipped` UI event
- **Fix**: Add `skipped_exercise: Optional[str]` to `WorkoutStateUpdate`; teach the prompt to set it; engine reads it and publishes `WorkoutStateChangedEvent` with the field

**I-06. TURN_DETECTION uses llama-3.3-70B for 4-state grammar**
- **File**: `voice/models.py` (TURN_DETECTION)
- **Impact**: Overkill for the task; 3× cost vs llama-3.1-8b
- **Fix**: Bench llama-3.1-8b-instant on the same prompt; if accuracy holds, swap

**I-07. WORKOUT_STATE may be oversized post-#109**
- **File**: `voice/models.py` (WORKOUT_STATE = `gpt-4.1-2025-04-14`)
- **Impact**: Higher cost than needed for what's still mostly text mutation
- **Fix**: Test `gpt-4o-mini` with strict schema; if accuracy on timer-field detection holds, swap

**I-08. No multi-provider fallback chain**
- **File**: `voice/llm/__init__.py` — `create_llm_provider()` has no fallback logic
- **Impact**: Cerebras down → workout mode broken; Groq down → turn detection stalls; OpenAI down → standard mode and state-updater both broken
- **Fix**: Add per-role fallback chains (Cerebras→Groq for workout, OpenAI→Groq for state)

### LOW severity

**I-09. `_format_activity_duration` singular/plural bug**
- **File**: `voice/pipeline/components/ui_event_emitter.py` `_format_activity_duration()`
- **Impact**: "Plank: 12 minutes 1 seconds" instead of "1 second" — cosmetic
- **Fix**: One-line ternary

**I-10. Audio frames not enveloped (documentation gap)**
- **File**: `docs/EVENT_BASED_ARCHITECTURE.md`
- **Impact**: New readers might wonder why TTS audio doesn't have `{category, type, payload}` wrapper
- **Fix**: Add a paragraph to the spec doc explaining the binary/JSON split

## 7. Recommended Action Plan (post-audit)

### Phase A — already in flight
- **PR #107** (open) — covers I-02 (voice_score plumbing) + ambient-mode guards + QuestionTracker ModelSpec. **Merge first.**

### Phase B — new (~1 day each)
- **B1**: Remove stale stopwatch references from responder prompts (I-01) + verify dated model IDs (I-04). Easy wins, half-day total.
- **B2**: Add `skipped_exercise` field + prompt rule (I-05) + tiny activity-timer pluralization fix (I-09).

### Phase C — architectural cleanup
- **C1**: Make CONVERSATION_PROMPT mode-aware (I-03)
- **C2**: Bench TURN_DETECTION smaller model (I-06)
- **C3**: Migrate WORKOUT_STATE to gpt-4o-mini (I-07)

### Phase D — reliability
- **D1**: Multi-provider fallback chain (I-08)
- **D2**: Awaited Mongo flush + retry queue (carried over from prior audit)

## 8. Diff vs prior audit (`docs/VOICE_PIPELINE_AUDIT_2026_05_01.md`)

### Resolved by intervening PRs
| Prior issue | How resolved |
|-------------|--------------|
| Beep PCM injection / iOS audio race | PR #108 — UIEventEmitter sends JSON UI events instead of TTS PCM |
| `play_sound` tool, `audio_cues.py`, `sound_cue.py` deprecated | PR #108 — files deleted, prompts updated to "no play_sound" |
| Speaker gate hard-reject creating context gaps | PR #110 — soft-reject; full conversation timeline preserved |
| Activity timer / auto-rest reasoning unclear | PR #109 — state-updater schema + prompt covers it cleanly |

### Resolved by PR #107 (open)
- Voice-aware responder + state-updater
- Ambient-mode silence guards (session-end summary, reconnection)
- QuestionTracker ModelSpec

### Still outstanding (post #107 merge)
- **I-01** stale stopwatch refs (NEW since prior audit — introduced by #109 cleanup miss)
- **I-03** mode-blind CONVERSATION_PROMPT (CARRIED OVER)
- **I-04** dated model IDs (CARRIED OVER)
- **I-05** `skipped_exercise` not surfaced (NEW since prior audit — uncovered by deeper trace)
- **I-06** turn-detection oversize (CARRIED OVER)
- **I-07** WORKOUT_STATE oversize, also given new responsibilities (CARRIED OVER + INTENSIFIED by #109)
- **I-08** multi-provider fallback (CARRIED OVER)
- **I-09** activity-timer plural bug (NEW)
- **I-10** audio binary documentation (NEW)

### What's NOT changed (still good)
- 6-layer prompt architecture in `prompt_builder.py`
- Persona consistency across conversation prompts
- Top-K speaker gate with VAD-trim + peak-norm
- Pre-roll buffer in BatchSTTAdapter
- Strict structured outputs on classifier and responder
- Speech table centralized in UIEventEmitter

---

Generated by 5 parallel `Explore` agents on 2026-05-02.
