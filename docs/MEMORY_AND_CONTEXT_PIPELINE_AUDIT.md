# Memory & Context Pipeline Audit

**Status:** open — pre-fix snapshot
**Author:** captured from on-call analysis of the May 31 / June 1 test calls
**Scope:** every component that feeds the voice AI's agenda, framing, and
follow-up recall — pre-conversation context, question engine, responder
context, post-conversation processing, nightly jobs.

> **Why this document exists.** A targeted investigation found multiple
> bookkeeping bugs that silently degrade the AI's ability to remember
> the user and ask the right question well. Individually each looks
> small. Together they undermine the product thesis. This file catalogs
> every issue with file paths and line numbers so we can fix the whole
> chain in one pass instead of chasing symptoms.

---

## 1. The product thesis we are protecting

The voice interface only beats a UI checklist when the AI does the work
of remembering, prioritizing, and framing. Specifically the AI needs:

1. **The right agenda** — knowing which questions matter today
   (gap detection, follow-ups, patterns to check).
2. **The right timing** — not asking about a 3am wakeup at 9pm, not
   re-asking what was just answered.
3. **The right framing** — *"two days post-legs, how are the quads?
   you hit 100×5 last time"* is answerable in one breath. *"How are
   your legs?"* is a UI-equivalent question through voice — the worst
   of both worlds.

The architecture supports this through:

- **Module memories** — per-domain context the AI brings into questions
- **Question engine** (5 phases) — decides what to ask, ranked by priority
- **Question tracker** — covers the agenda during the call
- **Caching layer** — makes session start feel instant
- **Post-conversation pipeline** — writes back so the next call is better

Take any piece out and the product collapses to a generic chatbot. The
bugs below quietly take pieces out.

---

## 2. The data-flow chain

```
                    ┌─────────────────────────┐
                    │ Nightly jobs            │ ──► writes to memories
                    │ (memory_refresh,        │     and patterns
                    │  pattern_lifecycle,     │
                    │  recovery_precompute)   │
                    └────────────┬────────────┘
                                 │
                                 ▼
                    ┌─────────────────────────┐
                    │ Module memories +       │ ──► fetched by
                    │ Events + Patterns       │     pre-conversation
                    │ (MongoDB)               │     context builder
                    └────────────┬────────────┘
                                 │
                                 ▼
   Session start ► CheckInContextCache ─► PreConversationContext builder
                   (state machine,         │
                    poll worker, fallback) │
                                           ▼
                              QuestionEngine 5 phases
                              (gap checks, situational,
                               memory follow-ups,
                               dedup/merge, formatting)
                                           │
                                           ▼
                              PreConversationContext object
                                           │
                                           ▼
                      Responder LLM (in-call) ─► User
                                           │
                                           ▼
                              Conversation transcript
                                           │
                                           ▼
                    Post-conversation pipeline (Lambda)
                    ┌──────────────────────────────────┐
                    │ Flow 1: event_storage.py         │ ──► event docs
                    │ Flow 2: memory_update.py         │ ──► memory docs
                    │ pattern_update / activation      │ ──► pattern docs
                    └──────────────────────────────────┘
                                           │
                                           ▼ (NOT TRIGGERED today)
                              CheckInContextOrchestrator
                              .request_recompute()
```

Every issue below sits on one of those arrows.

---

## 3. The smoking guns

These are the two bugs most directly responsible for the live failures
observed in the May 31 test call ("AI didn't know which leg workout the
user meant," `TrainingMemory` + `CaffeineMemory` + `SupplementsMemory`
failing to load).

### SG-1. Nightly job writes an invalid enum value into module memories

**File:** `calorify/pipeline/nightly_memory_refresh.py`
**Line:** 503

```python
if current_status in ("active", "occasional"):
    entry["status"] = "lapsed"
else:
    entry["status"] = "fading"  # ← invalid for caffeine/supplements
```

The decay job is module-agnostic but module schemas are not:

- `SleepMemory` allows `FADING` (sleep/schema.py:200)
- `CaffeineMemory.status` allows only `active|occasional|lapsed`
  (caffeine/schema.py:43)
- `SupplementsMemory.status` allows only `active|occasional|lapsed`
  (supplements/schema.py:36)

So every nightly run that touches a caffeine or supplements template
with a `None`/unknown status corrupts that template entry. The next
session start can't read the memory at all (Pydantic validation fails).

**Evidence in logs (May 31, 10:51:48 / 15:36:03):**
```
WARNING: Failed to fetch supplements memory
  templates.usual_supplements.0.status:
    Input should be 'active', 'occasional' or 'lapsed' [input='fading']

WARNING: Failed to fetch caffeine memory
  templates.morning_caffeine.0.status:
    Input should be 'active', 'occasional' or 'lapsed' [input='fading']
```

### SG-2. Module memory writes do not coerce LLM strings

**File:** `calorify/pipeline/memory_update.py`
**Line:** 535

```python
for field_update in response.structured_field_updates:
    mongo_update["$set"][field_update.field_path] = field_update.new_value
```

`new_value` is the raw string returned by the LLM. A `_coerce_memory_field_update`
helper exists at line 634 and is correctly called on the core memory
update path (line 237), but the **module memory update path does not
call it**. The LLM can therefore write `pr_records.pull-up.weight_kg
= "bodyweight"` literally, where the schema requires `float`.

**Evidence in logs (May 31, 10:51:48 / 15:36:03):**
```
ValidationError: 17 validation errors for TrainingMemory
  pr_records.bench press: Input should be a valid dictionary
                          [input_value='{"exercise_name":"Bench..."}'] (JSON string!)
  pr_records.pull-up.weight_kg: Input should be a valid number
                                [input_value='bodyweight']
  pr_records.skipping_rope.volume: Field required
  pr_records.jumping\ jack.exercise_name: Field required
  ...
```

The combination of SG-1 and SG-2 means:
1. The LLM writes garbage to fields it shouldn't.
2. The nightly job writes more garbage, by enum.
3. Both compound silently because neither write path validates.

---

## 4. Catalog of every issue, by layer

### Layer A — Writers produce invalid data

| ID | File:line | Issue |
|---|---|---|
| **A1** | `pipeline/nightly_memory_refresh.py:503` | Writes `"fading"` to template entries regardless of whether the module schema accepts it. **(Smoking gun SG-1.)** |
| **A2** | `pipeline/memory_update.py:535` | Writes raw LLM strings to typed module memory fields with no coercion. **(Smoking gun SG-2.)** |
| **A3** | both writers | No round-trip Pydantic validation after write. Corruption is undetectable until the next read fails. |
| **A4** | `pipeline/memory_update.py:552-559` | `_run_module_memory_update` swallows exceptions, returns `{"error": ...}`. Conversation is marked processed. No retry queue, no alerting. |

### Layer B — Readers are intolerant

| ID | File:line | Issue |
|---|---|---|
| **B1** | `core/base_memory.py:from_mongo (line 85)` | Strict `cls.model_validate(data)`. One bad field nukes the entire memory document. No partial-recovery mode. |
| **B2** | `voice/pre_conversation_context.py:_fetch_module_memories (line 556)` | Catches the validation error, logs a warning, then silently drops the module from the memories dict. Downstream readers cannot tell the module was supposed to be there. |

### Layer C — Failures are invisible

| ID | File:line | Issue |
|---|---|---|
| **C1** | `voice/question_engine/engine.py:_find_memory (line 302)` | Returns `None` on miss. No raise. Silent-drop propagates into every Phase 1a gap checker. |
| **C2** | `voice/question_engine/engine.py:_run_module_gap_checks (line 297)` | Catches per-module exceptions with `logger.warning(... exc_info=True)`. A crashing gap check (e.g. the `nutrition.py:80` NoneType+int bug we saw earlier) produces zero intents with no user-visible signal. |
| **C3** | engine logs | Phase 1a/2/3 log counts of intents produced — but don't distinguish "no gap detected" from "memory failed to load" from "checker crashed." Identical log line. |
| **C4** | all layers | No instrumentation on degraded coverage. No metric for "fraction of modules loaded successfully this call," "which modules silently produced zero intents," or "warnings rate per call." Engineers + product cannot see the half-broken state without grepping logs. |
| **C5** | `voice/pre_conversation_context.py` | When module memory load fails, no fallback memory (e.g. empty defaults) is substituted. The module just disappears. |

### Layer D — Responder is structurally information-starved

| ID | File:line | Issue |
|---|---|---|
| **D1** | `voice/pre_conversation_schema.py:PreConversationContext (line 123)` | Does NOT carry `module_memories` at all. Responder mid-call sees only `questions`, `raw_intents`, `brief_facts`, and `active_pattern_summaries`. |
| **D2** | `voice/pre_conversation_schema.py:BriefFacts (line 84)` | A thin summary: `last_workout`, `last_sleep`, `active_illness`, `active_injury`, `cycle_phase`, `recent_mentions_summary`. Does **not** include PRs, training baselines, streak, caffeine/supplements templates, sleep baselines, exercise frequency per week. The question engine consumes those upstream to frame Phase 5 questions, but the responder can't follow up on them with the underlying data because it never sees the data. |
| **D3** | architecture | When the user asks the AI a question that requires the underlying memory ("which intense leg workout?"), the responder genuinely has no path to recover — even if all memories loaded perfectly upstream. **This is the architectural finding that goes deeper than the load bug.** Memory failures make the agenda generic; responder blindness makes the conversation generic even when the agenda is good. |

### Layer E — Cache invalidation gaps

| ID | File:line | Issue |
|---|---|---|
| **E1** | `pipeline/event_storage.py` & `pipeline/memory_update.py` | Post-conversation processing does NOT call `CheckInContextOrchestrator.request_recompute()` at the end. Two calls 30 minutes apart can read a cache that does not reflect events stored after the first call. |
| **E2** | `app/check_in_context/orchestrator.py:_TIME_WINDOWS (line 60)` | Freshness uses 4 hard time-of-day buckets (0-6/6-12/12-18/18-24). A context computed at 17:55 is stale at 18:01 even if everything else is fine. |
| **E3** | `app/check_in_context/service.py:MAX_POLL_SECONDS (line 42)` | 15s poll cap. Exposes the ~30s sequential compute time of the pre-conversation context builder. Phases 2 (situational LLM) and Phase 3 (memory follow-ups LLM) are independent and could parallelize — both read the same `shared_ctx`. |

### Layer F — Question engine internals

| ID | File:line | Issue |
|---|---|---|
| **F1** | `voice/question_engine/engine.py:Phase 4 (lines 189-203)` | Dedup/merge/prioritize logs pre- and post-counts but not per-intent kept/dropped reasons. A bug here could over-dedupe and shrink the agenda silently. |
| **F2** | engine | No fallback questions when all module checks return zero. An entirely degraded call gets only the opener and the Phase 3 follow-ups. |
| **F3** | `voice/pre_conversation_context.py:53` vs `:475` | `RECENT_EVENTS_DAYS = 14` in code; comment says "last 3 days." Code wins; comment is stale. Sanity check on whether the value drifted. |
| **F4** | `voice/question_engine/engine.py:104` | The events-summary log line stringifies a dict — fine, but doesn't separate "no events for module X" vs "events not fetched for module X." |

---

## 5. How these compound — the doom loop

1. New user has their first few calls. Some template entries are created
   with `status=None` (no recurring pattern detected yet).
2. The nightly job (A1) sees `status=None, frequency_14d>=1` going quiet
   and writes `"fading"`. ✗ Caffeine/Supplements memory now invalid.
3. Next session starts. Read (B1) throws ValidationError. (B2) drops the
   module from the memories dict.
4. Phase 1a (C1) sees `memory=None`, returns nothing. Phase 2 LLM gets
   weaker situational context. Phase 3 memory follow-ups can still fire
   from `VoiceAIMemory` prose but lose all structured grounding.
5. Question generation for that module produces zero intents. Logs (C2,
   C3, C4) make this look identical to "no gap detected." Engineering
   notices nothing.
6. Responder mid-call (D1, D2) doesn't have the module memory anyway —
   not even as a fallback — so it can't recover with ad-hoc follow-ups.
7. User experiences a generic conversation. They wonder why the AI
   doesn't remember things they said two days ago.
8. Post-conv (A2) writes more invalid LLM strings into the now-half-broken
   memory. Memory may not even round-trip parse after this round.
9. Nightly job (A1) runs again. Decays more entries to `"fading"`.
10. Each subsequent call is worse than the last. This is the opposite of
    memory-first.

The user-visible symptom never changes — calls just feel a little less
sharp each time — so there is no point where a metric jumps and forces
attention. The system rots quietly.

---

## 6. Worked example — May 31 test call

| Time | What happened |
|---|---|
| 15:36:03 | `[PRE-CONV] Failed to fetch training memory` — 17 validation errors. `pr_records.bench press` is a JSON string. `pr_records.pull-up.weight_kg = "bodyweight"`. |
| 15:36:03 | `[PRE-CONV] Failed to fetch supplements memory` — `status='fading'` not in enum. |
| 15:36:03 | `[PRE-CONV] Failed to fetch caffeine memory` — `status='fading'` not in enum on `morning_caffeine[0]` and `evening_caffeine[0]`. |
| 15:36:05 | `[QUESTION-ENGINE] Phase 1a: 2 module gap intents` (sleep + training memory-followup-fallback). Caffeine, supplements, training-structured all produced zero. |
| ~15:37 | AI asks: *"how are your legs feeling today after that intense leg workout?"* (sourced from Phase 3 prose follow-up, not from TrainingMemory). |
| ~15:37 | User asks: *"which intense leg workout? what day was that?"* |
| ~15:37 | AI replies: *"I'm not sure which day it was, sorry."* — TrainingMemory never loaded (B2), and even if it had, the responder doesn't have access to module memories (D1). |

This is the product failing in real time, on a recorded call, caused by
SG-1 and SG-2 cascading through B1, B2, C1, D1.

---

## 7. Fix priority

Tiered by impact-per-effort, top to bottom.

### Tier 1 — Stop the bleeding (~1–2 days)

- **A1**: `nightly_memory_refresh.py:503` — per-module status mapping
  (read the module's schema enum at runtime, or hardcode a per-module
  map). Centralizing on `lapsed` everywhere is the simplest path if no
  module actually needs `fading` semantics distinct from `lapsed`.
- **A2**: `memory_update.py:535` — call `_coerce_memory_field_update`
  for module memory updates (same as the core memory path at line 237).
  This blocks the LLM from writing the wrong type.
- **B1**: `base_memory.py:from_mongo` — partial-recovery mode. Per-field
  try/except: keep parseable fields, replace unparseable ones with
  field defaults, log the bad fields with full path. Return a degraded
  memory rather than nothing.

### Tier 2 — Restore visibility (~1 day)

- **C3 + C4**: structured coverage log per call. Per-module
  load_succeeded / produced_intents / crashed counts. Easy to grep,
  easy to upgrade to a metric. Add a single `[PRE-CONV-COVERAGE]` log
  line that summarises the whole call.
- **A3**: post-write round-trip validation. After every memory write,
  Pydantic-validate the doc. If it doesn't parse, the write is
  rejected and an exception is raised — let the caller decide whether
  to retry or alert.

### Tier 3 — Close invalidation gaps (~1 day)

- **E1**: call `CheckInContextOrchestrator().request_recompute(user_id,
  reason="post_conversation")` from the tail of the post-conversation
  pipeline. One line.
- **E2**: replace bucket-staleness with a sliding window (e.g. context
  is fresh if its `ready_at` local-hour is within ±2h of the current
  local-hour AND age < FRESHNESS_MAX_AGE).

### Tier 4 — Fix responder blindness (~2–4 days)

- **D1 + D2**: extend `PreConversationContext` to carry a richer
  "responder fact-pack" — a curated projection of module memories that
  the responder might need to follow up on. At minimum: `pr_records`,
  `training_baselines`, `caffeine_templates`, `supplements_templates`,
  `streak`. Smaller than raw memories, larger than `BriefFacts`. Spec
  it before building.

### Tier 5 — Performance (as needed)

- **E3**: parallelize Phase 2 and Phase 3 in the question engine. Both
  read the same `shared_ctx`, neither depends on the other's output.
  Cuts cold-start compute roughly in half.
- **A4**: retry queue for failed module memory updates.

### Cleanup (independent)

- **F3**: fix the 3-days/14-days comment in
  `voice/pre_conversation_context.py`.
- **F1**: log per-intent kept/dropped reasons in Phase 4.

---

## 8. What "done" looks like

After Tiers 1–3 land:

- A user with a broken caffeine/supplements memory still gets a
  full call. Bad fields are surfaced in logs and fixed on next write.
- The next call after a successful conversation reads a fresh cache
  that knows about the just-stored events.
- Engineering sees a single coverage log line per call and can tell
  at a glance which modules are unhealthy.
- No write path can persist a document that won't round-trip parse.

After Tier 4 lands:

- The responder can answer "which intense leg workout?" because it
  has the PR / session-history projection from `TrainingMemory`. The
  voice interface starts feeling like the AI knows the user, not just
  remembers a summary of them.

This is the bar we need to hit before any new feature work touches
memory or questions. Adding more on top of a corrupt-by-default
foundation will only multiply the rot.

---

## 9. Out-of-scope (already in flight)

- Workout-state intent + reducer rewrite (branch
  `arpit/workout-state-intent-reducer`, PR #127).
- ElevenLabs STT replay buffer + per-event logging (same branch).
- Extractor prompt fixes for `clarification_extend` / R6 / R7 (same
  branch).
- Flutter reconnect after phone-call interruption (Flutter side).

These are tracked elsewhere and are not part of this audit's fix plan.
