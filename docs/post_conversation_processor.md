# Post-Conversation Processor — Subjective Tracking Design Discussion

> **Status:** Open discussion, no implementation committed.
> **Purpose:** Capture what we've concluded, what we've explored, and what's
> still open — so we can resume this discussion later without losing context.
> Updated as the discussion evolves.

---

## 1. The problem we're trying to solve

Convert highly unstructured raw conversational data (workout transcripts —
full of noise, tangents, corrections, mid-set chatter) into **highly
structured data that conforms to schemas**, without losing meaningful
subjective detail the athlete expressed.

The product is two things at once:
- **A workout logger** — what was done (exercises, sets, reps, weights, drills).
- **A subjective tracker** — how it felt, what was observed, what's worth
  noticing over time. *This is the part that defines whether the product
  actually delivers on its promise.*

The hard part is the long tail of subjective signal — the things an elite
athlete tracks that we cannot pre-anticipate ("ankle stability on weighted
starts", "hip drive height", "lead leg sharpness", "ground contact time"). We
cannot define a fixed taxonomy without cutting off the long tail; we cannot
leave everything as free text without losing trend-ability.

**Loose industry analogy (background, not a constraint):** Reducto/Opennote
solve "make dense unstructured info navigable." Our problem rhymes but isn't
the same — Reducto's input is a static artifact (PDF) where structure is
visually encoded and recoverable. Ours is a recording of a *process* where
the structure doesn't exist in the transcript at all and has to be
*synthesized* from sparse, vague, sometimes contradictory utterances.
Closer to writing up a noisy interview than to OCR.

---

## 2. Key reframes / insights from the discussion

### Synthesis, not extraction
The post-processor isn't recovering structure that's already in the
transcript. It's *constructing* structure from a messy process recording.
Athletes correct themselves ("80 — wait, 85"), refer back ambiguously,
trail off. There's no single "correct" extraction; there's a
most-defensible reconciliation.

### Two distinct sub-problems hiding in one
- **Sub-problem A — Workout log.** Objective skeleton: exercise, set, rep,
  weight, time, RPE-as-a-scale. Schema is mostly known even with open
  vocabulary. Errors are auditable. Hard but bounded.
- **Sub-problem B — Subjective layer.** Open vocabulary. Signal often
  implicit. Schema must evolve per-user. This is where the product moat
  lives and where current capture fails.

They want different pipelines, different evals, different tolerance levels.
Trying to solve both with one mental model creates most of the confusion.

### The product moat
*Not* "we track subjective things." The sharper version: **"we don't
pre-decide the vocabulary."** That's the actual bet. Any closed taxonomy
betrays the product promise on first contact with a serious athlete.

---

## 3. Decisions we've landed on

### D1. Normalize at write, not aggregate at read.
Structured form is committed at ingestion time, not derived on each query.

**Why:** the downstream consumer is a pattern-detection LLM running
continuously. It needs stable structured input to reason against. Aggregate-
at-read would re-derive structure on every pattern run — expensive, and
*unstable* (same data yields different patterns on different runs because
clustering is sensitive to query phrasing).

**Implication:** the post-processor must load the user's existing tracked-
vocabulary state and reason against it at write time, not extract in a vacuum.
This is a richer pipeline than "transcript in, JSON out."

### D2. Transcript is the source of truth. Live-loop signals are discardable telemetry (for v1).
The post-processor re-derives structure from the transcript. Live-loop
classifications, intermediate workout state, etc. are *not* trusted as
inputs.

**Why:** avoids amplifying live-loop errors. Makes evaluation cleaner
(one inference path). Keeps the live loop free to optimize for *responsiveness*
without also owning *correctness*.

**Revisit later:** once we have stable evals, live-loop signals could be fed
as *priors* (not commitments) to reduce extraction cost. Not a starting point.

### D3. Per-user evolving overlay on a fixed core skeleton.
The schema is two layers:
- **Fixed core skeleton (does not evolve):** exercise, set, rep, weight,
  time, RPE-as-scale, the standard structured fields. Same for every user.
  This is the anchor everything hangs off.
- **Per-user evolving overlay:** the long tail — drill names, subjective
  metrics, custom body-part references, evolving vocabulary. *This* is the
  live entity that grows, merges, splits, renames per user.

**Why not one global schema that evolves for everyone:** one user's "tight"
pollutes another user's "tight." Merges become wrong across users.

**Why not no schema (free text):** can't trend, can't feed pattern LLM.

### D4. Three load-bearing feasibility assumptions (acknowledged, not deeply discussed yet).
Parked but on record:
1. **Not every mention becomes a tracked metric.** A promotion threshold
   (recurrence, emphasis, follow-up) is required. Soft promise: "we capture
   everything as raw and *promote* what's worth tracking."
2. **Per-user vocabulary grows over time.** First mention = candidate.
   Recurrence = promote. Renaming = merge. Stateful per-user.
3. **User in the loop, periodically.** Some review cadence (merge / rename
   / archive candidate metrics). Without this, drift over months is
   inevitable.

If any of these collapses on inspection, the whole approach needs reopening.

---

## 4. Architecture direction (proposed, not committed)

Three pieces working together:

### Stage 1 — Event extraction (exists today)
Transcript → `TrainingEvent` with objective skeleton + prose notes at the
right anchors (per-set, per-drill, per-interval). This is `event_storage.py`
as it stands.

### Stage 2 — Subjective signal synthesis (new)
Reads the TrainingEvent (notes + objective context) + the user's existing
registry. Mines structured subjective signals from prose. Emits
`SubjectiveSignal` objects anchored to the right sub-unit. Proposes new
candidate metrics for the registry when it encounters something unrecognized.

### Per-user subjective metric registry (the load-bearing third piece)
Holds the canonical metric definitions for this user. Without this, Stage 2
produces ad-hoc subjective objects per session with fresh labels each time —
which doesn't solve the trending problem.

**The Stage 2 loop:**
1. Load user's registry as context
2. For each prose note in the TrainingEvent, attempt to map to known metrics
3. Where it can't, propose a new candidate metric
4. Emit SubjectiveSignal objects with stable metric labels
5. Update registry (counters, last-seen, candidate-or-promoted state)

### Storage choice
SubjectiveSignal lives in **its own collection**, referencing back to the
parent TrainingEvent + an anchor path (e.g., `strength_data.exercises[0].sets[2]`
or `sport_specific_data.drills[1]`).

**Why separate:** clean separation between "what objectively happened"
(TrainingEvent, mostly solved) and "what subjective signals were captured"
(SubjectiveSignal, the evolving overlay). Also gives subjective signals a
*natural cross-module home* — same machinery can handle subjective stuff
mentioned in a quick call about sleep as in a workout.

**Trade-off accepted:** requires joins for some UI views; anchor paths can
become brittle if event schemas change.

---

## 5. Registry detail — scoped metrics

The registry is not a flat list. Each entry carries a **scope**:

| Scope type | Example | Trend behavior |
|---|---|---|
| **session** | "energy", "mental clarity" | Trends across all sessions |
| **exercise** | "lat tightness on deadlift" | Only meaningful within deadlift events |
| **drill** | "explosive intent on bounding" | Only within that drill |
| **global** | "form breakdown" | Concept-level trend; per-exercise instances roll up but can also be sliced ("form breakdown on bench specifically") |

**Registry entry fields (sketch):**
- `metric_name` — canonical label
- `scope_type` — session | exercise | drill | global
- `scope_value` — e.g., "deadlift" if exercise-scoped, null if session-scoped
- `user_id`
- `state` — candidate | promoted | archived
- `first_seen`, `last_seen`, `occurrence_count`
- (later) aliases the system has merged into this entry

**SubjectiveSignal fields (sketch):**
- Reference to registry metric (the canonical scoped concept)
- Anchor (parent event id + sub-anchor path)
- Value (form TBD — see open question on what "trend" means)
- Source quote (the prose it was extracted from)
- (maybe) confidence

---

## 6. Current schema reality — what we have, what we don't

### What the current `TrainingEvent` schema delivers well
- Open-string identifiers where they matter (`exercise_name`, `drill_name`,
  `MobilityFocusArea.area`) — accepts any exercise/drill.
- Four-way discriminated union (strength/cardio/sport_specific/mobility) with
  auto-reconciling validator for mis-labeled training_type.
- `notes` at every nesting level — session, exercise, set, drill, interval,
  focus area.
- `DrillBlock.metrics` JSON-string hatch for sport-specific custom metrics.
- Closed-vocabulary subjective fields that *do* work as trends: RPE
  (everywhere), `feel.energy`, `feel.focus`, `feel.strength`,
  `performance_quality`, `quality_rating` (drill), `flexibility_rating`
  (mobility), `pain_during` (mobility), `soreness_areas`.
- PR records per exercise (TrainingMemory.pr_records, normalized name key).
- Baselines: weekly volume, session count, session RPE, per-exercise frequency.
- Day-keyed training templates.

### Gaps identified
- **Store-anything ≠ track-anything.** Open strings allow capture but there's
  no canonicalization layer. "Bench press" / "Bench Press" / "BP" / "barbell
  bench" become four trend lines after lowercase-strip. Fragments at the
  long tail.
- **No per-user metric registry exists.** The hatches (notes,
  `DrillBlock.metrics`) are there, but nothing aggregates or canonicalizes
  what goes into them.
- **`feel` is closed.** Five subjective dimensions baked in. "Mood",
  "mental clarity", "form quality" have no structured home.
- **DrillBlock has `reps: Optional[int]`, not a list of attempts.**
  Per-rep subjective signals inside a sport-specific drill collapse into
  drill-level prose notes. (Compare to `StrengthExercise` which has a
  `sets: List[StrengthSet]` — per-set anchoring works for strength but not
  for sport-specific drills.) This is a real anchoring-fidelity gap.

---

## 7. Current product experience — what users get today (no changes)

### For a standard recreational lifter
Probably feels like a complete product. Voice-driven log + PR board +
training streak + weekly volume chart + session RPE trend + energy/focus
trends + standard summaries. Better than typing into a spreadsheet.

### For an elite athlete (e.g., the hurdles track-and-field walkthrough)
Three layers of experience:

**1. During the session — good.** Hands-free capture. Live AI responsive.
Workout state tracking. Real value just from voice-first convenience.

**2. Right after — accurate logger.** Drills captured with names, reps,
intensity, RPE. Prose notes preserved at the right anchor. Notes are
*visible in session detail*, not lost.

**3. Over weeks — ceiling hit fast.** They get:
- Session RPE over time
- Weekly volume (strength days only)
- Weekly session count
- Training streak
- Standard energy/focus/performance trends
- PR board for canonical lifts (squat, clean, deadlift)

They do *not* get:
- Trends on custom technical/subjective signals (ankle stability, hip drive,
  lead leg sharpness, ground contact)
- Search across notes
- Longitudinal view of `focus_cue` per drill
- Per-rep granularity inside drills (collapsed to drill-level prose)
- Any pattern detection on the long tail

**Honest summary of the current experience:** "Best voice-driven workout
logger I've used. Captures sessions accurately, preserves my notes, basic
trends are there. But it doesn't trend the things I actually care about —
the technical work and drill-specific subjective signals. The 'subjective
tracker' promise isn't really delivered."

### Middle ground worth flagging (no Stage 2 build)
Before committing to the full Stage 2 + registry build, there's a much
cheaper move: **surface what's already in the notes.**
- Keyword search across user's notes ("show me every session where I
  mentioned 'ankle'")
- On-demand LLM summaries ("what subjective patterns appear in my last 30
  days of training notes?")
- Frequency widgets ("you mentioned 'hip' 12 times this month")

Doesn't deliver real trending but gives qualitative visibility. Cheap.
Might be enough for v1 of a "subjective awareness" surface while the full
machinery is planned.

---

## 8. Open questions — undecided

### Q1. What does "trend" concretely mean?
Three honest options for the y-axis of a subjective trend chart:
- **Sentiment polarity** (-1/0/+1 per mention; average over time)
- **Frequency of mention** (count per week/month)
- **Ordinal rating extracted from prose** (1-10 via LLM)
- **Or layered combination of the above**

Different choices imply different Stage 2 outputs and different UI. Until
this is picked, Stage 2 can't be specified.

### Q2. Per-rep anchoring for sport-specific drills
Either accept drill-level granularity (lose per-rep fidelity for a hurdler's
"rep 1 vs rep 2" tracking) **or** extend `DrillBlock` to hold a list of
attempts the way `StrengthExercise` holds a list of sets. Real schema
question.

### Q3. Lifecycle handling for evolving metrics
- Athlete bumps weighted start load 5kg → 7kg: is "ankle stability on
  weighted starts" the same metric continuing, or a new one?
- Athlete renames a drill: merge or new?
- Athlete drops a drill entirely: archive registry entry? Surface to user?
- Scope expansion: when does a drill-scoped metric become exercise-group-scoped
  or global? Auto-after-N-occurrences? User confirmation?

### Q4. Eval discipline
No way today to know if Stage 2 is doing a good job. Not a v1 blocker but
a trust blocker. Need a hand-labeled set of ~20-30 sessions to measure
extraction quality, scope correctness, registry merge accuracy.

### Q5. Volume management
A serious athlete generating 20-30 subjective mentions/session × 200
sessions/year = 4000+ raw mentions. Without aggressive auto-merging via
embeddings + user curation UI, the registry becomes noise.

### Q6. UI for the curation step
We've committed that user-in-the-loop is required. We haven't designed it.
What's the cadence (weekly digest? prompted in-session?) and the UI
affordances (merge / rename / archive / promote)?

---

## 9. Explicitly parked / not yet discussed

- **Bounded vs. unbounded vocabulary** as a sharper framing than
  subjective-vs-objective. Surfaced once, agreed to skip for now.
- **Three feasibility assumptions** (D4) — acknowledged, not pressure-tested.
- **Implementation details** — file structure, prompt design, LLM model
  selection, indexing, etc. All downstream of the open questions above.
- **Cross-module subjective signals** — same machinery should serve quick
  calls about sleep, mood, etc. — but we focused this discussion on
  workout context only.

---

## 10. Where to pick up next

When resuming, the most useful next step is probably **Q1 (what does
"trend" mean concretely)** — it unlocks the ability to specify Stage 2's
output shape, which unlocks everything downstream.

Q2 (per-rep anchoring) is independent and could be discussed in parallel.

Q3 (lifecycle) is hard and probably needs a few real user scenarios to
think through, not abstract discussion.

Q4 and Q5 are practical/operational and don't block design.
Q6 (curation UI) needs design work, not engineering discussion.

---

*End of current state. Last updated: discussion captured 2026-05-24.*
