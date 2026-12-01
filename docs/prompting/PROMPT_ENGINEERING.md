# Prompt Engineering Guide

A reference for writing reliable LLM prompts across the project. The core idea:
prompt structure should mirror the logical shape of the task. There is no single
"best" structure — there are a handful of task shapes, each with a backbone that
fits it.

This guide is **the standard for prompt work in V2 (`calorify/`)**. Any change
to an LLM prompt — classifier, state-updater, responder, post-conversation
extractor, voice-AI greeting, on-the-fly insights, system prompts in
`calorify/voice/prompts.py`, etc. — should be checked against this guide before
shipping.

---

## Part 1: The Core Principle

Before writing any prompt, answer four questions:

1. **What does the model actually have to do?** Transform, classify, generate,
   extract, reason, or plan?
2. **What's the logical order of operations?** Is there a required sequence
   (with gates and overrides), or are sub-tasks independent?
3. **Where are the known failure modes?** What does the model get wrong most
   often? Those points need extra structural prominence.
4. **What's stable vs. dynamic?** Static instructions go at the top
   (cacheable); per-call context goes at the bottom (fresh attention).

Once these are answered, the structure mostly chooses itself.

---

## Part 2: Task Shapes

Most prompts fit one of these shapes. Identify the shape before writing.

### Shape 1: Transformation

**Task:** Receive X, produce Y. Sub-tasks are mostly independent. Mapping is
mechanical.

**Backbone:**
1. Role (one sentence)
2. What you'll receive (input schema)
3. Tasks to perform (parallel numbered list, each with rule + examples)
4. Pass-through rules (what NOT to modify)
5. Output format (full schema with placeholders)
6. Notes / edge cases

**Why it works:** No decision order required. Flat lists are easy to maintain.
Co-located examples teach the pattern per sub-task.

### Shape 2: Classification / Routing

**Task:** Pick a category. Often involves gates, overrides, and conditional
logic.

**Backbone:**
1. Role (one sentence)
2. Output schema (classes, fields, multi-label rules)
3. Decision procedure as ordered steps with explicit early-exits
4. Canonical examples (positive and negative)
5. Per-turn dynamic context (last)

**Why it works:** The model has to think in a specific order. Procedural
structure prevents the "voting across rules" failure mode where the model
considers all rules in parallel and picks the highest-scoring one instead of
cascading through gates.

**Key technique:** Each step ends with "Stop." or "Continue." Explicit
termination prevents over-reasoning.

### Shape 3: Generation

**Task:** Produce open-ended content (writing, code, design). Quality is judged
on style and usefulness.

**Backbone:**
1. Role + voice / persona
2. Constraints (do's and don'ts)
3. Style examples (more important than rules for tone)
4. Context (audience, purpose, length)
5. The actual request

**Why it works:** Style is taught by demonstration, not specification. Examples
come before the request so the model has the target voice loaded when it starts
generating.

### Shape 4: Extraction

**Task:** Pull structured data from unstructured input.

**Backbone:**
1. Role
2. What to extract (field-by-field with definitions)
3. Examples for each field, including edge cases
4. Handling missing / ambiguous / contradictory evidence
5. Output schema
6. Input

**Why it works:** Extraction usually fails on edge cases (missing fields,
ambiguous evidence, contradictions), so those need first-class treatment, not
footnotes.

### Shape 5: Reasoning / Analysis

**Task:** Produce judgment. The thinking is the deliverable.

**Backbone:**
1. Role + perspective / expertise
2. What good analysis looks like (criteria, frameworks)
3. The input / situation
4. Instruction to think step-by-step before concluding
5. Output format (separate reasoning from conclusion)

**Why it works:** Forcing explicit reasoning before the conclusion improves
quality. The model commits less prematurely.

### Shape 6: Agentic / Multi-step

**Task:** Loop through think → act → observe with tools.

**Backbone:**
1. Goal / success criteria
2. Available tools and when to use each
3. Planning instruction (think before acting)
4. Stopping condition (when is the goal met)
5. Final output format

**Why it works:** Loops need exit conditions. Without explicit stopping
criteria, models either quit early or loop forever.

---

## Part 3: Universal Elements

Regardless of shape, every prompt should have:

| Element          | What it is                                                   | Where it goes                                                              |
|------------------|--------------------------------------------------------------|----------------------------------------------------------------------------|
| Role             | One-sentence identity                                        | Top                                                                        |
| Output schema    | Explicit field names, types, semantics — even if a parser enforces it | Near the top, before logic                                        |
| Examples         | Worked input → output pairs                                  | Co-located with rules (transformation/extraction) or in a dedicated block (classification) |
| Constraints      | Hard rules, isolated from prose                              | Their own section, often bulleted                                          |
| Dynamic context  | Per-call variables                                           | Bottom (for caching + recency)                                             |

---

## Part 4: Structural Principles

These apply across all shapes:

**1. Match priority to position.**
Models attend most to the start and end (primacy + recency). The middle is the
weakest position. Put the highest-priority rule first, the dynamic context
last, and never bury an override in the middle.

**2. Order rules by decision flow, not by topic.**
Don't group rules by what they're about ("voice rules," "mode rules"). Group
them by the order the model needs to apply them. The prompt is pseudocode the
model executes — write it like procedural logic, not documentation.

**3. State each rule once.**
Repetition creates contradictions. The model will find subtle inconsistencies
and resolve them unpredictably. Exception: the most failure-prone constraint
can be reinforced at the point of emission (e.g., in the output schema itself).

**4. Make termination explicit.**
For procedural prompts, every step should say "Stop" or "Continue." For
agentic prompts, the stopping condition must be unambiguous. Models over-reason
when they're not told when to stop.

**5. Separate static from dynamic.**
Static instructions go at the top — they're cacheable and form the stable
backbone. Dynamic per-call context goes at the bottom. This improves both
latency and reliability.

**6. Schema in the prompt, not just in the parser.**
Even when using structured outputs, restate the schema in the prompt. The
model behaves better when it "sees" the expected shape as part of its
instructions.

**7. Use a consistent reasoning template.**
If the prompt asks for reasoning, give it a format ("Step N fired: <one-line
justification>"). Free-form reasoning becomes post-hoc rationalization.
Templated reasoning forces the model to actually follow the procedure.

**8. Visual formatting carries meaning.**
Bulleted lists read as constraint sets. Code blocks read as exact-match. Prose
reads as guidance. Use the format that matches how you want the content
treated. Don't mix rules and examples in the same paragraph — separate them
visually.

**9. Negative examples matter.**
Show what doesn't fire each output, not just what does. False positives are
usually the harder failure mode.

**10. Don't fight the model with prose; route around it with code.**
If a rule is purely deterministic (e.g., "if voice_score < 0.3, ignore"), don't
ask the LLM to enforce it — enforce it in code before the LLM call. Reserve
the LLM for judgment that actually requires reasoning.

---

## Part 5: Failure Mode → Fix

When prompts misbehave, map the symptom to a structural fix.

| Symptom                                       | Likely cause                                  | Structural fix                                              |
|-----------------------------------------------|-----------------------------------------------|-------------------------------------------------------------|
| Model ignores an override rule                | Rule is buried mid-prompt                     | Move override to step 1 with "Stop."                        |
| Inconsistent answers on similar inputs        | Rules contradict each other                   | Audit for duplication; state each rule once                 |
| Over-reasoning, ignoring obvious cases        | No early-exit instructions                    | Add "Stop." to gating steps                                 |
| Wrong field types in output                   | Schema only in parser, not in prompt          | Restate schema with placeholders in prompt                  |
| Style drift on long generations               | Style taught by rules, not examples           | Add 2-3 style examples before the request                   |
| Edge cases fail                               | No edge-case section                          | Add explicit "handling ambiguous / missing input" rules     |
| Model "votes" across rules                    | Rules listed in parallel without order        | Restructure as ordered procedure                            |
| Cultural / domain bias in output              | Examples cluster in one domain                | Diversify example set                                       |
| Over-confident wrong answers                  | No reasoning step before conclusion           | Require explicit reasoning field with template              |
| Latency too high on hot path                  | Doing deterministic work in LLM               | Move deterministic checks to code                           |

---

## Part 6: Workflow for Writing a New Prompt

A repeatable process:

1. **Name the task shape out loud.** "This is a classification with three
   gates." "This is a transformation with independent sub-tasks." If you can't
   name it, the structure won't work.
2. **Sketch the logic before writing prose.**
   - Transformation: list the sub-tasks
   - Classification: draw the decision tree
   - Generation: collect 2-3 style examples
   - Extraction: list the fields with edge cases
   - Reasoning: list the criteria for good analysis
   - Agentic: define the tool set and stopping condition
3. **Pick the backbone for that shape from Part 2.**
4. **Write the prompt following the backbone.** Resist the urge to invent a new
   structure.
5. **Add examples last.** It's tempting to start with examples, but the rules
   and structure should come first; examples illustrate, they don't replace
   structure.
6. **Read the prompt as if you were the model.** Top to bottom, with no prior
   context. Note any moment where you'd have to re-read or backtrack. Each one
   is a structural bug.
7. **Pressure-test failure modes before shipping.** Run 10-20 tricky examples.
   Each failure should be traceable to a specific structural cause (use the
   table in Part 5).

---

## Part 7: Workflow for Fixing an Existing Prompt

When a prompt is misbehaving in production:

1. **Identify the shape.** What is it actually trying to do?
2. **Check structural alignment.** Does its backbone match the shape from Part
   2? If not, that's the first thing to fix — and usually the highest-impact
   fix.
3. **Find the failure pattern.** Use the table in Part 5 to map symptom →
   structural cause.
4. **Avoid the "add another bullet" trap.** If a rule keeps failing, the fix is
   rarely "say it again, louder." It's usually a structural change: move it
   earlier, give it its own section, or extract it to code.
5. **Audit for repetition and contradiction.** State each rule once.
6. **Move deterministic logic out of the prompt.** Any rule that can be
   enforced by code should be.

---

## Part 8: When Structure Matters Less

Structural rigor pays off most when:
- The prompt is in a hot path (latency / cost / consistency-sensitive)
- You're running on a smaller or cheaper model (less general reasoning to paper
  over messy prompts)
- The task has real reliability requirements (errors compound downstream)
- The prompt is frequently updated (good structure makes maintenance tractable)

Structure matters less when:
- It's a one-off task on a frontier model
- The output is human-reviewed before use
- The prompt is being prototyped and will be rewritten soon

Don't over-engineer prototypes. Do invest in structure for anything in
production.

---

## Part 9: The Mental Model

Prompt structure is like API design. There is no single best API — REST,
GraphQL, RPC, event-driven all coexist because each fits a different shape of
problem. The skill isn't memorizing the "best" approach; it's recognizing the
shape of your problem and reaching for the matching pattern.

After a while this becomes instinctive. You read a problem and immediately
know: "This is a classification with overrides — I need a procedural-steps
backbone." Or: "This is a transformation — flat list of sub-tasks, co-located
examples." Or: "This is generation — examples teach the voice, not rules."

The goal of this guide isn't to give you a template to copy. It's to make the
recognition step fast and consistent across the team.

---

## Where prompts live in this codebase

For convenience, the main prompt locations in `calorify/` (V2):

| File                                                       | Prompt(s)                                           | Shape                                |
|------------------------------------------------------------|-----------------------------------------------------|--------------------------------------|
| `calorify/voice/workout/classifier.py`                     | `CLASSIFIER_SYSTEM_PROMPT`                          | Classification / Routing             |
| `calorify/voice/workout/state_updater.py`                  | `SYSTEM_PROMPT`                                     | Transformation (text-block rewrite)  |
| `calorify/voice/workout/responder.py`                      | Responder system prompts                            | Generation                           |
| `calorify/voice/pipeline/components/turn_detector.py`      | Turn-detector prompt                                | Classification                       |
| `calorify/voice/prompts.py`                                | Layered system prompts (LAYER_1..LAYER_6)           | Generation / Composition             |
| `calorify/voice/prompt_builder.py`                         | Runtime assembly logic for the above                | —                                    |
| `calorify/voice/pre_conversation_prompts.py`               | Pre-conversation context generation                 | Generation + Extraction              |
| `calorify/pipeline/event_storage.py`                       | Post-conversation event extraction                  | Extraction                           |
| `calorify/pipeline/memory_update.py`                       | Module memory update prompts                        | Transformation / Extraction          |
| `calorify/pipeline/workout_summary.py`                     | Workout summary generation                          | Generation                           |
| `calorify/pipeline/ui_summary.py`                          | UI summary generation                               | Generation                           |

When editing any of the above (or adding new prompts), apply this guide.
