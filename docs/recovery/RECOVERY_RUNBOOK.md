# CalorifyAI — Recovery Engine: Complete Reasoning Runbook
> Architecture · Protocol · Rules · Edge Cases

This document is the complete specification for the CalorifyAI Recovery Engine. Any person, engineer, or LLM following this runbook should be able to assess the recovery state of any athlete on any given day with full confidence.

---

## 0. Purpose and Philosophy

The Recovery Engine is the core intelligence of CalorifyAI. Its job is to tell any athlete, on any given day, how recovered they are across each physiological system — and why — so they can make an informed decision about how hard to train.

This runbook defines everything: what data is consumed, how it is reasoned over, what rules apply in what situations, and what the output looks like. It is complete and self-sufficient. No external reference should be needed.

### Core Philosophy

- **No scores.** Narratives grounded in the athlete's own data.
- **No generic advice.** Every output is personalised to this specific person's baseline.
- **Trends over snapshots.** One data point is noise. Patterns are signal.
- **Conservative when uncertain.** Overestimating recovery is more dangerous than underestimating it.
- **Explainable always.** Every conclusion must be traceable to specific inputs.
- **Consistent.** Same inputs must produce the same assessment every time.

### What This Runbook Covers

- Full input registry — every data point the engine can consume
- User scenarios — cold start through established user, returning from break, injury, illness
- Personal recovery fingerprint — how individual parameters are learned and applied
- The complete 12-step reasoning protocol
- Dynamic factor weighting — how signal importance shifts with context
- Priority rules — what to do when signals conflict
- Data sparsity handling — what to do when inputs are missing
- Output specification — the structured state object and narrative format
- Edge cases — menstrual cycle, doubles, break return, plateau, psychological stress

---

## 1. Input Registry

Everything the engine can consume. Inputs are divided into five categories. Not all inputs are available in all scenarios — the protocol handles missing data explicitly. All inputs are drawn from a rolling 21-day window with decaying weights.

### 1.1 Training Inputs

| Input | How Captured | Required? | Notes |
|---|---|---|---|
| Sport / activity type | Voice log | Yes | Determines which sub-accounts are loaded |
| Muscle groups targeted | Derived from sport + description | Yes | Engine infers if not explicit |
| Session duration | Voice log | Yes | — |
| Volume | Voice log | Yes | Sets × reps × weight / distance / laps |
| Intensity | Voice log | Yes | Pace, weight, perceived difficulty |
| RPE (Rate of Perceived Exertion) | Asked explicitly post-session | Yes | 1–10 scale. Core fatigue signal. |
| Session completion | Voice log | Yes | Completed as planned / cut short / extended |
| Intra-day session count | Derived | Auto | Multiple sessions same day flagged |
| Time between sessions | Derived | Auto | Spacing affects compounding fatigue |
| Pain or injury mentions | Voice log | When present | Any mention triggers injury flag |
| Training type combination | Derived | Auto | Strength + endurance same day = interference flag |

### 1.2 Wellness Inputs

| Input | How Captured | Required? | Notes |
|---|---|---|---|
| Sleep duration | Morning check-in voice | Yes | Hours slept |
| Sleep quality | Morning check-in voice | Yes | 1–5 scale |
| Time to fall asleep | Morning check-in voice | Optional | Difficulty falling asleep = stress / CNS flag |
| Night waking | Morning check-in voice | Optional | Woke during night yes/no |
| Morning freshness | Morning check-in voice | Yes | How rested on waking 1–5 |
| Energy level | Morning check-in voice | Yes | 1–5 general energy |
| Motivation to train | Morning check-in / mentioned | When present | Lagging fatigue indicator |
| Soreness | Morning check-in voice | Yes | Location + severity 1–5 |
| Resting heart rate | Manual measurement on waking | Optional | 5–7 bpm above baseline = systemic fatigue flag |
| Caloric intake adequacy | Nutrition log | Yes | Adequate / deficit / surplus |
| Carbohydrate availability | Nutrition log | Yes | Critical for glycogen replenishment |
| Protein intake + timing | Nutrition log | Yes | Post-session protein yes/no |
| Hydration | Mentioned / derived | Optional | — |
| Caffeine intake | Nutrition log | Optional | High caffeine can mask fatigue signals |
| Alcohol | Nutrition log | When present | Any alcohol reduces deposit quality |
| Psychological stress | Voice — any mention | When present | Life stress consumes same cortisol bandwidth as training |
| Illness symptoms | Voice — any mention | When present | Triggers illness protocol |
| Menstrual cycle phase | Tracked separately | When tracked | 4 phases each modify deposit and fatigue sensitivity |

### 1.3 Historical Inputs

| Input | Source | Window | Purpose |
|---|---|---|---|
| All sessions | Training log | 21 days rolling | Acute and chronic load calculation |
| All wellness check-ins | Check-in log | 21 days rolling | Deposit quality trend |
| RPE trend | Derived from sessions | 14 days | Core fatigue signal — rising RPE at fixed load |
| Weekly volume trend | Derived | 6 weeks | Chronic load baseline, acute:chronic ratio |
| Personal parameters | Learned over time | Ongoing | Recovery fingerprint — see Section 2 |
| Training phase | Derived or declared | Current | Accumulation / overreaching / deload / peak |
| Peak day target | User declared | When set | Informs readiness overlay and tapering logic |
| Last menstrual period date | User tracked | When tracked | Phase calculation |

### 1.4 Onboarding Inputs (Cold Start Only)

| Question | What It Informs |
|---|---|
| How long have you been training consistently? | Training age → debt tolerance, detraining rate, bank strength |
| How many days per week do you typically train? | Chronic load baseline prior |
| What sports or activities do you do? | Sub-account mapping, sport category defaults |
| How hard do you typically push — controlled or all out? | Intensity tendency, debt behaviour prior |
| How long until you feel recovered after a hard session? | Deposit rate prior, recovery curve shape |
| Does one bad night of sleep significantly affect your performance? | Sleep sensitivity parameter |
| Do you get sore easily or rarely? | Local fatigue sensitivity |
| Are you currently in a hard training block, tapering, or just maintaining? | Current phase prior |
| Any current injuries or niggles? | Injury flag, affected sub-accounts |
| Do you have any target event or competition coming up? | Peak day target, planning mode |

### 1.5 Derived Inputs (Computed by Engine)

| Derived Signal | How Computed | Used In |
|---|---|---|
| Acute load per sub-account | Sessions last 5 days × volume × intensity × RPE | Step 3 — acute load |
| Chronic load baseline | Average weekly volume last 3–6 weeks | Step 2 — baseline establishment |
| Acute:chronic ratio | This week load / recent weekly average | Step 9 — warnings |
| RPE trend | RPE at same workload over last 7–14 days | Step 5 — systemic fatigue |
| Streak scores per factor | Consecutive days signal present in same direction | Step 6 — dynamic weighting |
| Training type interference flag | Strength + endurance same or consecutive day | Step 3 — load calculation |
| Detraining adjustment | Break length × training age factor | Pre-check — break return |
| Menstrual phase | Days since last period | Pre-check — phase modifier |
| Data completeness score | % of expected inputs present | Step 11 — confidence adjustment |

---

## 2. Personal Recovery Fingerprint

Every athlete has a unique recovery profile. These personal parameters are what make the engine personalised rather than generic. They are never hardcoded — they are learned from the individual's own historical data.

> **The reasoning protocol is the same for everyone. The parameters it uses are unique to each person.** This is the core of how the engine handles infinite athlete variability.

### 2.1 Parameters

| Parameter | What It Represents | How Learned | Default (Cold Start) |
|---|---|---|---|
| Deposit rate | How quickly this person replenishes recovery per day | RPE recovery speed after hard sessions | Category default, adjusted by onboarding |
| Debt tolerance | How many consecutive hard sessions before breakdown signals appear | Observed before fatigue flags emerge | Low for beginners, higher for advanced |
| Recovery curve shape | Fast bouncer vs slow steady recoverer | Days to return to baseline RPE post hard session | Inferred from training age + onboarding |
| Sleep sensitivity | How much one bad night impacts next day performance | Correlation between sleep quality and next-day RPE | Self-reported in onboarding |
| Systemic bleed rate | How much hard training in one area suppresses others | Cross-account fatigue patterns in data | Lower for advanced athletes |
| Bank strength | Overall systemic capacity — CNS and hormonal resilience | Training age + consistency pattern | Scales with training age |
| Training age | Years of consistent structured training | Onboarding, updated over time | Self-reported |
| Stress sensitivity | How much life stress suppresses deposit | Correlation between stress mentions and performance | Medium default |
| Plateau threshold | How many weeks of flat load before under-stimulation flag | Derived from load + RPE stability period | 4 weeks |

### 2.2 Cold Start vs Established Parameters

| Phase | Parameter Source | Confidence | Action |
|---|---|---|---|
| Day 1–3 (cold start) | Onboarding answers + sport category defaults | Low | Conservative assessments, flag as estimates |
| Day 4–21 (early data) | Blend of onboarding + emerging observed patterns | Medium | Observed behaviour overrides self-report when conflict |
| Week 3+ (established) | Fully derived from personal observed history | High | Category defaults irrelevant, full personalisation |
| Return from break (7+ days) | Previous parameters with detraining adjustment applied | Medium | Limit reduced, deposit rate temporarily lower |

### 2.3 Training Age Classification

| Training Age | Characteristics | Detraining Rate | Bank Strength |
|---|---|---|---|
| Beginner (< 1 year) | Low limit, weak bank, high systemic bleed | Fast — significant drop after 5–7 days | Low |
| Intermediate (1–4 years) | Moderate limit, developing bank | Moderate — meaningful drop after 10–14 days | Medium |
| Advanced (4–8 years) | High limit, strong bank, low bleed | Slow — limit preserved up to 2–3 weeks | High |
| Elite (8+ years) | Very high limit, very strong bank | Very slow — deep physiological adaptations | Very high |

---

## 3. User Scenarios

Before running the reasoning protocol, identify which scenario applies. This determines available inputs, trust levels, and which modifiers are active.

| Scenario | Trigger Condition | Available Inputs | Trust Level | Key Adjustment |
|---|---|---|---|---|
| A — Cold Start | Days 1–3, no observed history | Onboarding only | Low | Use category defaults, flag all as estimates |
| B — Early Data | Days 4–21 | Onboarding + partial observed | Medium, rising | Blend defaults with emerging patterns |
| C — Established User | Week 3+ | Full 21-day history | High | Full personalisation, no category defaults |
| D — Return From Break | Gap of 7+ days in training log | Previous history + gap | Medium | Apply detraining adjustment to limit |
| E — Injury Present | Pain or injury flag in any recent log | Any of above | Varies | Separate affected account, structural flag |
| F — Illness Present | Illness symptoms mentioned | Any of above | Medium | Reduce all accounts, increase sleep weight |
| G — Peak Day Declared | User has set a target competition or PR date | Any of above + target date | High | Activate readiness overlay and taper logic |
| H — Menstrual Tracking Active | User tracks menstrual cycle | Any of above + cycle data | High | Apply phase modifiers throughout protocol |

---

## 4. The Sub-Account System

The engine tracks recovery across four sub-accounts plus a bank (systemic) score. Each sub-account represents a physiological system that can be independently loaded and independently recovered.

| Account | What It Represents | Primary Sports / Activities | Recovery Timeline |
|---|---|---|---|
| Lower Body | Quads, hamstrings, glutes, calves, hip flexors | Running, cycling, squats, lunges | 48–96 hours |
| Upper Body | Shoulders, chest, back, arms | Swimming, pressing, pulling | 48–72 hours |
| Core / Stabilisers | Trunk, lower back, rotators | All sports, especially throwing, rowing | 24–48 hours |
| Cardiovascular / Aerobic | Heart, lungs, mitochondrial system | All endurance — run, bike, swim | 24–48 hours |
| Bank (Systemic) | CNS + hormonal system — global capacity | All heavy or high-volume training | 48–120 hours |

> **The bank is not just another sub-account.** When the bank is depleted, all sub-account balances are pulled down regardless of their individual state. A depleted bank overrides local recovery.

### 4.1 Sport-to-Sub-Account Mapping

| Sport / Activity | Primary Load | Secondary Load | Bank Impact |
|---|---|---|---|
| Running | Lower body, cardiovascular | Core | Moderate — high for long / hard runs |
| Cycling | Lower body, cardiovascular | Core | Moderate |
| Swimming | Upper body, cardiovascular | Core | Moderate |
| Triathlon (full session) | All accounts simultaneously | — | Very high |
| Powerlifting / Heavy strength | Lower body, upper body, core | — | High — major CNS demand |
| Sprinting / Track | Lower body, CNS | Core | Very high CNS impact |
| Throwing (javelin, shot put) | Upper body, core, CNS | Lower body | High CNS |
| Team sport (football, basketball) | Lower body, cardiovascular | Upper body, CNS | High |
| Yoga / Mobility | Core, minor all | — | Very low |
| Active recovery (easy walk, easy swim) | Minimal all | — | Negative — reduces bank depletion |

---

## 5. The Reasoning Protocol

Twelve steps executed in order for every assessment. Steps cannot be skipped. Each step's output feeds into subsequent steps.

> **This protocol is the same for every athlete, every sport, every scenario.** What changes between athletes are the personal parameters applied within each step — not the steps themselves.

---

### STEP 0 — Pre-Checks
*Run before anything else*

Check for three conditions that fundamentally change all subsequent parameters. Handle these first.

#### 0a — Injury or Illness Check

- Scan last 7 days of voice logs for any pain, injury, or illness mention
- If injury present: flag affected sub-account as structurally compromised — mark as **unavailable**, not just low
- If illness present: activate illness modifier — reduce all accounts by 20–40% depending on severity, increase sleep weight to dominant
- Injury and illness are handled on a separate logic path from recovery. They are structural flags, not fatigue signals.

#### 0b — Break Detection

- Check for gaps of 7+ days with no training log entries
- If break detected: calculate detraining adjustment per training age:
  - **Beginner:** limit reduced significantly after 5–7 days. At day 14 assume 20–30% limit reduction.
  - **Intermediate:** meaningful reduction after 10–14 days. At day 14 assume 10–15% reduction.
  - **Advanced:** minimal reduction up to 21 days. At day 14 assume 5% reduction.
  - **Elite:** very minimal reduction. At day 14 assume 2–3% reduction.
- Balance after break is assumed high (rest period). Limit is adjusted downward per above.
- On return: be conservative. Connective tissue deconditions faster than muscle — injury risk spikes regardless of how the athlete feels.

#### 0c — Menstrual Phase Modifier (if tracked)

| Phase | Days (Approximate) | Deposit Modifier | Fatigue Sensitivity | Performance Window |
|---|---|---|---|---|
| Follicular (post-period) | Days 1–13 | +10–15% | Lower | Good — push hard |
| Ovulation | Days 13–15 | +15–20% | Lowest | Peak — best performance window |
| Luteal (post-ovulation) | Days 15–26 | -10–20% | Higher | Moderate — controlled training |
| Menstrual | Days 26–28 + flow | -20–30% | Highest | Low — prioritise recovery |

- Apply phase modifier to deposit rate and fatigue sensitivity **before all subsequent steps**
- If athlete mentions feeling unusually fatigued during menstrual or late luteal phase — this is expected, not a breakdown signal

---

### STEP 1 — Identify Scenario
*Determine which user situation applies*

Using the scenario table from Section 3, identify which scenario or combination of scenarios applies today. Multiple scenarios can be active simultaneously (e.g., Scenario C + Scenario G + Scenario H).

- Record active scenarios — they determine which inputs are trusted and which defaults are used
- If cold start (Scenario A or B): all outputs must be flagged as estimated with lower confidence
- If peak day declared (Scenario G): activate readiness overlay in Step 10

---

### STEP 2 — Establish Personal Baseline
*What is normal for this specific person?*

All signals are only meaningful relative to this person's baseline. Establish it before interpreting anything.

**From historical data (Scenario C — established user):**
- Typical weekly training volume — average sessions per week, typical total load
- Typical sleep duration and quality — personal average
- Typical RPE at their standard session types — what RPE do they usually report for a moderate run, a hard lift, etc.
- Typical recovery speed — how many days between hard sessions do they naturally take
- Current personal parameters from fingerprint — deposit rate, sleep sensitivity, debt tolerance

**From onboarding (Scenario A/B — cold start):**
- Use onboarding answers as baseline priors
- Apply sport category defaults adjusted by training age classification
- Flag baseline as estimated

**Plateau detection (check every assessment):**
- If load has been stable (within 10% variance) for 4+ consecutive weeks AND RPE has been stable AND performance has been flat → flag as **plateau**, not fatigue
- Plateau means the athlete needs more stimulus, not more recovery. This is a different recommendation entirely.

> **Warning:** Plateau looks similar to healthy maintenance but has different implications. The advice for a plateaued athlete is to increase stimulus, not rest more. Never conflate the two.

---

### STEP 3 — Calculate Acute Load Per Sub-Account
*Last 5 days — immediate fatigue state*

For each sub-account, calculate how much stress was applied in the last 5 days. This is the primary driver of local fatigue.

**Load calculation per session:**

`Session Load Score = Volume × Intensity × RPE Weight`

- Volume: number of sets × reps for strength / distance or duration for endurance
- Intensity: relative to personal baseline — above baseline = higher multiplier
- RPE weight: RPE 1–5 = low / RPE 6–7 = moderate / RPE 8–9 = high / RPE 10 = maximum

**Temporal decay — sessions within 5 days are weighted:**

| Days Ago | Weight Applied to Load Score |
|---|---|
| Today / yesterday | 100% |
| 2 days ago | 80% |
| 3 days ago | 60% |
| 4 days ago | 35% |
| 5 days ago | 15% |

**Special modifiers:**
- Consecutive days hitting same sub-account: add **15% compounding penalty** per consecutive day beyond the first
- Intra-day doubles under 8 hours apart: treat as **1.4× single session load** for that sub-account
- Training type interference (strength + endurance same or consecutive day): add **10% bank penalty** beyond normal loads
- Incomplete session (cut short): reduce load score proportionally

**Output: Acute Load Rating per sub-account**

| Rating | Meaning |
|---|---|
| Low | Minimal recent stress on this account |
| Moderate | Normal training load present |
| High | Heavy recent loading — significant fatigue expected |
| Very High | Excessive loading — depletion likely |

---

### STEP 4 — Assess Deposit Quality — Last 3 Nights
*How well has recovery been replenished?*

For each of the last 3 nights, assess how much was deposited back into the accounts. Deposit quality is the primary driver of recovery rate.

| Factor | Strong Deposit | Adequate Deposit | Poor Deposit | Very Poor Deposit |
|---|---|---|---|---|
| Sleep duration vs personal baseline | At or above baseline | Within 30 min below | 60–90 min below | 90+ min below |
| Sleep quality | 4–5 / 5 | 3 / 5 | 2 / 5 | 1 / 5 |
| Morning freshness | 4–5 / 5 | 3 / 5 | 2 / 5 | 1 / 5 |
| Alcohol | None | None | 1–2 drinks | 3+ drinks |
| Caloric intake | Adequate or surplus | Adequate | Moderate deficit | Large deficit |
| Carbohydrate availability | Adequate | Moderate | Low | Very low |
| Post-session protein | Yes within 2 hours | Yes, delayed | Minimal | None |
| Psychological stress | None or low | Low | Moderate | High / acute |
| Menstrual phase modifier | Follicular / ovulation | Neutral | Late luteal | Menstrual |

- Rate each night as Strong / Adequate / Poor / Very Poor based on convergence of factors above
- Weight the three nights: **last night = 60%, night before = 30%, night before that = 10%**
- Output: Composite deposit quality score — Strong / Adequate / Poor / Very Poor

---

### STEP 5 — Check for Systemic Fatigue — The Bank
*Is the central system depleted?*

The bank represents CNS and hormonal state. A depleted bank overrides local sub-account states. Check for convergence of systemic signals.

**CNS Fatigue Indicators:**
- RPE trending upward on same workloads over last 7 days
- Motivation low for 2+ consecutive days
- Athlete mentions feeling flat, heavy, or unmotivated without prompting
- Explosive feel or sharpness noticeably reduced (relevant for sprint or power athletes)

**Hormonal Fatigue Indicators:**
- 3+ consecutive hard training days
- Consistently poor deposit quality (sleep, nutrition, stress) for 3+ days
- Athlete mentions low mood, irritability, or unusual fatigue not explained by a single session
- Menstrual phase: late luteal or menstrual phase adds baseline hormonal load

| Bank Score | Trigger Condition | Effect on Sub-Accounts |
|---|---|---|
| Full | No systemic signals present | No penalty — sub-accounts reflect local fatigue only |
| Moderate | 1–2 systemic signals present | All sub-account balances reduced by 10–15% |
| Low | 3–4 systemic signals present | All sub-account balances reduced by 20–30% |
| Depleted | 5+ systemic signals OR acute illness | All sub-accounts reduced by 35–50%. Training not advised. |

> **A depleted bank is the highest priority signal in the entire protocol.** It overrides all other reasoning. When the bank is depleted, individual sub-account balances are unreliable and should not be used to justify training intensity.

---

### STEP 6 — Calculate Dynamic Factor Weights
*Context determines what matters today*

The importance of each signal is not fixed. It scales with how much it is deviating from the personal baseline and for how long. Calculate streak scores before applying any factor to the assessment.

| Signal | Single Day | 2–3 Day Streak | 4+ Day Streak | Special Condition |
|---|---|---|---|---|
| Poor sleep | Low weight — noise | Medium weight — signal | High weight — dominant | — |
| Good sleep (recovery buffer) | Low positive | Medium positive buffer | Strong buffer — resilient to one bad night | — |
| Training load above normal | Low weight | Medium weight | High weight — overreaching flag | — |
| Low motivation | Noise — ignore | Moderate signal | Strong fatigue signal | — |
| Caloric deficit | Minimal impact | Moderate deposit suppression | Significant suppression | — |
| Alcohol | Moderate deposit hit | Compounding hit | Major deposit suppression | Any night = applies |
| Psychological stress | Low weight | Medium weight | High weight | Acute crisis = immediate high weight |
| Menstrual phase | N/A — phase is sustained | N/A | N/A | Phase overrides single-day variations |
| Pain mention | Immediate flag regardless of streak | — | — | Never noise |

- **Convergence rule:** if 3 or more factors each carry medium weight simultaneously, treat combined effect as high weight and lean assessment decisively in that direction
- **Buffer rule:** a strong positive streak (e.g., 6 consecutive good sleep nights) creates a resilience buffer that absorbs one bad night without significant impact

---

### STEP 7 — Calculate Sub-Account Balances
*Local recovery state per account*

For each sub-account, calculate today's balance using all preceding outputs.

**Balance Calculation Formula (conceptual):**

Starting Balance = Previous day's balance carry-forward (estimated)

Then apply in order:
1. Subtract acute load penalty from Step 3 (scaled by personal deposit rate)
2. Subtract bank penalty from Step 5 (if bank is below Full)
3. Add deposit quality credit from Step 4 (scaled by personal deposit rate)
4. Add passive recovery bonus if this sub-account was not trained in 48+ hours (scaled by training age — advanced athletes recover faster passively)
5. Apply menstrual phase modifier from Step 0 if applicable
6. Apply dynamic weight adjustments from Step 6

**Personal parameter scaling:**
- Fast recoverer (high deposit rate): deposit credit is larger, load penalty decays faster
- Slow recoverer: deposit credit is smaller, load penalty persists longer
- High training age / advanced: passive recovery bonus is larger, systemic bleed is lower
- High sleep sensitivity: poor sleep reduces deposit credit more significantly

**Output: Balance 0–100 per sub-account with confidence level**

| Balance Range | State | Training Implication |
|---|---|---|
| 80–100 | Well recovered | Push hard — this account can handle high stimulus today |
| 60–79 | Moderately recovered | Train normally — good session possible, some fatigue present |
| 40–59 | Partially recovered | Reduce intensity 15–25% — session productive but not peak |
| 20–39 | Significantly fatigued | Light work only or target a different account |
| 0–19 | Depleted | Rest this account — training here risks injury and blunts adaptation |

---

### STEP 8 — Identify Training Phase
*Where are they in the macro cycle?*

Phase determines whether current signals are expected and correct or warning signs of a problem.

| Phase | Indicators | Below Baseline Sessions | Expected Bank State |
|---|---|---|---|
| Accumulation | Steady load increase week over week | Some — expected | Moderate, declining slowly |
| Functional Overreaching | Load significantly above recent average, RPE rising | Yes — intentional. This is correct. | Low — intentional fatigue banking |
| Deload | Volume dropped 40–60%, intensity maintained | No — should feel easier | Recovering rapidly |
| Peak / Taper | Volume very low, intensity maintained or slightly up | No — performance rising | Full or near-full |
| Maintenance | Stable load, stable RPE, stable performance | Rarely | Moderate, stable |
| Undetermined / Cold Start | Insufficient data | Unknown | Use conservative defaults |

> **During functional overreaching, below-baseline performance is correct and expected. Do not flag it as a problem.** The protocol must know the phase to interpret signals correctly. The same declining RPE trend means opposite things in overreaching vs maintenance.

---

### STEP 9 — Check for Warnings and Flags
*What needs immediate attention?*

| Warning | Trigger | Priority | Action |
|---|---|---|---|
| Overreaching risk | 4+ consecutive hard sessions outside planned overreaching block | High | Flag deload due. Advise reduction today. |
| Injury risk spike | Acute:chronic ratio > 1.3 (this week load > 130% of recent average) | High | Flag load spike. Conservative session advised. |
| Deload overdue | 3+ weeks of consistent high load with no easy week | Medium | Recommend deload this week |
| Plateau detected | 4+ weeks stable load + stable RPE + flat performance | Medium | Recommend stimulus increase, not more rest |
| Chronic poor sleep | 4+ consecutive nights poor deposit quality from sleep | High | Sleep is now dominant factor. Reduce training. |
| Connective tissue risk on return | Return from break of 7+ days | High | Conservative load regardless of athlete's feel |
| Bank depleted | 5+ systemic signals present | Critical | Rest or active recovery only |
| Taper on track | Peak day declared + trajectory correct | Positive flag | Affirm current approach |
| Taper off track | Peak day declared + fatigue too high for timeline | High | Adjust plan — extend taper or reduce load now |

---

### STEP 10 — Readiness Overlay
*Strategic context beyond biological state*

Recovery state tells you the biological truth. Readiness tells you what to do about it given context. These are separate but related.

**Standard readiness logic:**
- If today's recovery state is **high** AND tomorrow is a planned hard session → consider holding back slightly today to preserve capacity for tomorrow
- If today's recovery state is **moderate** AND the next 3 days are easy → push today, recovery time available
- If today's recovery state is **low** AND training phase is overreaching → this is expected, do the session at reduced intensity
- If today's recovery state is **low** AND training phase is NOT overreaching → unplanned fatigue, investigate cause, consider rest

**Peak day planning logic (Scenario G):**
- Calculate days to peak date
- Estimate based on personal deposit rate how many full repayment days are needed to reach full balance
- Work backwards: last hard session should be N days before peak where N = personal recovery curve length
- Flag if current fatigue trajectory is incompatible with reaching peak on target date — athlete needs to know now, not the day before
- Update plan daily based on actual check-in data — if athlete trained harder than recommended, push recovery recommendation forward

> **Readiness is not just about today.** It is about positioning the athlete optimally for the next 3–5 days given their current state and upcoming plans.

---

### STEP 11 — Data Sparsity Audit
*What is missing and how does it affect confidence?*

Users will not log every day. Missing data must be handled explicitly and conservatively.

| Missing Input | Assumption Applied | Confidence Impact |
|---|---|---|
| No morning check-in (after hard session) | Assume moderate fatigue — do not assume full recovery | Reduce confidence, lean conservative |
| No morning check-in (after rest day) | Assume reasonable recovery — neutral assumption | Minor confidence reduction |
| No nutrition log | Treat as neutral — neither credit nor penalise | Minor confidence reduction |
| No sleep log | Use previous night's pattern as estimate | Moderate confidence reduction |
| No RPE logged for a session | Estimate RPE from volume and intensity relative to baseline | Moderate confidence reduction |
| Gap in training data (7+ days) | Trigger break detection — do not assume training continued | Trigger Scenario D |
| No menstrual data despite tracking enabled | Skip phase modifier for this cycle only | No impact |
| Cold start — no history | Use onboarding priors and category defaults | Low confidence — flag all as estimated |
| No wellness data at all (training-only logger) | Do not produce recovery assessment — insufficient inputs | No recovery output until wellness data exists |

- Calculate data completeness score: % of expected inputs present for the assessment window
- Below 60% completeness: flag low confidence on all outputs
- Below 40% completeness: output is estimated only, heavily caveated in narrative

---

### STEP 12 — Synthesise and Generate Output
*Bring it all together*

**Synthesis check — consistent story or contradictions?**
- Consistent signals (high load + poor sleep + low motivation + rising RPE) → high confidence assessment, lean decisively
- Contradictory signals (high load but great sleep, strong motivation, normal RPE) → lower confidence, note contradiction explicitly in narrative, lean conservative
- Partially consistent → identify dominant signal cluster, note outliers

**Structured output object — always produced before narrative:**

The structured output is the ground truth. The narrative describes it. They must never contradict.

```json
{
  "accounts": {
    "lowerBody":  { "balance": 0-100, "trend": "rising|stable|declining", "confidence": "high|medium|low" },
    "upperBody":  { "balance": 0-100, "trend": "...", "confidence": "..." },
    "core":       { "balance": 0-100, "trend": "...", "confidence": "..." },
    "cardio":     { "balance": 0-100, "trend": "...", "confidence": "..." }
  },
  "bank":        { "balance": 0-100, "state": "full|moderate|low|depleted" },
  "phase":       "accumulation|overreaching|deload|peak|maintenance|undetermined",
  "keyFactors":  ["string", "string", ...],
  "warnings":    ["string", ...],
  "readiness":   { "recommendation": "string", "peakDayStatus": "on_track|at_risk|off_track|null" },
  "confidence":  "high|medium|low",
  "scenario":    ["A", "C", "G"],
  "narrative":   "string — generated from the above state"
}
```

**Narrative generation rules:**
- Every statement must be grounded in the athlete's own data — never generic
- No scores in the narrative — explain state in plain language
- Always state the key factors driving today's assessment
- If confidence is low — say so explicitly and explain why
- If signals contradict — acknowledge it honestly, explain what the dominant signal is and why
- If phase is overreaching — reassure athlete that below-baseline is expected and correct
- If plateau detected — clearly distinguish from fatigue and explain what is actually needed
- If menstrual phase is a significant factor — acknowledge it directly and matter-of-factly
- If returning from break — contextualise adjusted assessment against previous baseline
- If peak day set — always include a sentence on where they stand relative to plan
- Keep it concise: 3–5 sentences per account maximum, lead with the most important insight

---

## 6. Priority Rules — When Signals Conflict

Apply these rules in order when inputs tell contradictory stories. Higher priority rules override lower priority ones.

| Priority | Rule | Rationale |
|---|---|---|
| 1 — Highest | Injury and illness always override everything | Structural damage and sickness are not recovery variables. They are hard stops. |
| 2 | Observed behaviour beats self-report | If RPE data shows fatigue but athlete says they feel great, trust the RPE trend. People chronically misjudge their own recovery state. |
| 3 | Trends beat single data points | One bad night is noise. Three bad nights in a row is signal. Never make strong recommendations from single-day data. |
| 4 | Systemic signals beat local signals | A depleted bank overrides a high local sub-account balance. Global suppression is more dangerous than local fatigue. |
| 5 | Recent data beats older data | Last 5 days weighted far more than days 6–21. What happened two weeks ago is context, not the driver. |
| 6 | Phase context beats isolated signals | Below-baseline RPE in an overreaching block is not a problem. Same signal in a maintenance phase is a red flag. Always interpret signals in phase context. |
| 7 — Lowest | When genuinely uncertain, be conservative | It is better to slightly underestimate capacity than overestimate it. Recommending too much rest loses one training day. Recommending too much training risks weeks of injury recovery. |

---

## 7. Edge Cases and Special Situations

### 7.1 The Triathlete

The hardest recovery profile. All major sub-accounts are loaded almost every day across three disciplines. Standard single-sport recovery logic does not apply directly.

- Weekly volume per discipline is the primary metric — not individual session quality
- Training on fatigued legs is intentional — it is training specificity under fatigue, a deliberate adaptation target for Ironman racing
- The bank is almost always in moderate-to-low state during hard training blocks — this is expected, not alarming
- Deload structure: 3 hard weeks to 1 easy week is the standard — the bank never fully recovers during hard weeks
- Discipline ordering matters: swim → bike → run within a day is more recovery-friendly than run → bike → swim
- Red flag for triathletes: all three disciplines declining simultaneously over 2+ weeks — this is overtraining, not functional overreaching

### 7.2 The Strength Athlete

CNS intensity per session is paramount. Unlike endurance athletes, volume accumulation is secondary to quality of CNS output per session.

- Full CNS recovery between heavy sessions is more important than training frequency
- RPE 9–10 sessions require 72–96 hours of CNS recovery regardless of muscular readiness
- Feeling muscularly recovered does not mean CNS is ready — the engine must track these separately
- Competition peaking requires very precise taper — any training within 5 days of meet should be flagged carefully

### 7.3 The Sprinter / Power Athlete

Highest CNS demand per session of any sport. Technical degradation under CNS fatigue is the primary injury pathway.

- If CNS indicators show fatigue — do not recommend sprint or explosive sessions regardless of muscular state
- Jump height and explosive sharpness in warm-up is the most reliable real-time CNS readiness test
- Volume of maximal effort work is very low — quality of each rep matters more than total volume

### 7.4 Doubles — Two Sessions in One Day

- Under 6 hours between sessions: treat as compounded stress at **1.4× single session load** for affected sub-accounts
- 6–10 hours between sessions: treat as **1.2× load**
- Over 10 hours between sessions: treat as two separate sessions with partial recovery between
- Bank penalty applies regardless of session spacing — two sessions always stress the systemic system more than one

### 7.5 Caffeine Masking

- High caffeine intake (3+ cups or pre-workout) can mask fatigue signals in self-reported wellness
- If high caffeine is logged alongside unusually positive energy and motivation — apply a small conservative discount to the wellness inputs
- Caffeine does not improve actual recovery — only the perception of it

### 7.6 Psychological Stress and Life Events

- Stress activates the same HPA axis (cortisol pathway) as physical training — it is additive to training load on the hormonal system
- Any mention of stress, difficult life events, relationship issues, work pressure, or exam periods in voice logs should be captured and weighted
- Single mention = low weight. Repeated mentions over days = increasing weight.
- Acute crisis (e.g., bereavement, major life disruption) = immediate high weight, treat as equivalent to illness for deposit purposes

### 7.7 The Improving Athlete

- As the rolling window captures progressively stronger performance, personal parameters naturally update
- RPE at same workload trending down = deposit rate improving, debt tolerance increasing, limit rising
- The engine becomes less conservative as data shows a stronger athlete — this is correct and expected
- Rapid improvement over 2–3 weeks may lag slightly as old weaker-athlete data is still in the window — catches up fully by week 4

---

## 8. Output Specification

### 8.1 Structured State Object

Always produced first. Machine-readable. Deterministic given the same inputs. This is the ground truth.

- All account balances: 0–100 with trend and confidence
- Bank state: full / moderate / low / depleted
- Training phase
- Key factors driving assessment (3–5 most important signals)
- Active warnings list
- Readiness recommendation
- Peak day status if applicable
- Overall confidence level
- Active scenarios

### 8.2 Narrative

Always produced from the structured state. Never contradicts it. Human-readable.

**Structure of narrative:**
1. Opening: overall systemic state in one sentence — what the bank looks like and the dominant reason
2. Per-account summary: for each relevant account, balance state and the specific reason
3. Key insight: the most important thing for the athlete to know today — warning, reassurance, or recommendation
4. Readiness line: what this means for today's training and why
5. Peak day line (if applicable): where they stand relative to plan

**Narrative rules:**
- Grounded: every claim references the athlete's own data explicitly ('your RPE has been rising over the last 5 days on your standard run' not 'you seem tired')
- No scores: 'your legs are carrying significant fatigue' not 'lower body: 38/100'
- Honest about uncertainty: if confidence is low, say so
- Honest about contradictions: do not hide conflicting signals behind a neat narrative
- Phase-aware: never flag expected overreaching fatigue as a problem
- Concise: 150–250 words total for standard assessment

### 8.3 Confidence Levels

| Confidence | Conditions | Narrative Treatment |
|---|---|---|
| High | Established user + consistent signals + complete data + clear story | State conclusions directly |
| Medium | Early data OR some missing inputs OR minor contradictions | State conclusions with light hedging |
| Low | Cold start OR significant missing data OR strongly contradictory signals | Flag as estimated, explain limitations, be conservative |

---

## 9. Rolling Window Specification

| Window | Weight | Purpose |
|---|---|---|
| Last 5 days | High — 100% to 15% decaying | Acute load and deposit quality — immediate fatigue state |
| Days 6–14 | Medium — context weight | Chronic baseline reference, RPE trend, phase identification |
| Days 15–21 | Low — background context | Personal parameter learning, long-term trend only |
| Beyond 21 days | Not used in active assessment | Archived — used only for training age confirmation |

- Window rolls forward every day — oldest day drops off, today is added at full weight
- Personal parameters (fingerprint) are updated on a slower cadence — smoothed over the full window to prevent day-to-day parameter instability
- Phase identification uses 6-week window for chronic load baseline calculation

---

## 10. Quick Reference — Protocol Checklist

For any assessment, verify every step was completed:

| Step | Action | Output |
|---|---|---|
| Pre-check 0a | Injury / illness check | Structural flags set |
| Pre-check 0b | Break detection | Detraining adjustment applied |
| Pre-check 0c | Menstrual phase modifier | Phase modifier set |
| Step 1 | Identify active scenario(s) | Scenario list |
| Step 2 | Establish personal baseline | Baseline parameters set |
| Step 3 | Calculate acute load per sub-account | Load rating per account |
| Step 4 | Assess deposit quality last 3 nights | Composite deposit score |
| Step 5 | Check systemic fatigue — bank state | Bank score |
| Step 6 | Calculate dynamic factor weights | Streak scores and weights |
| Step 7 | Calculate sub-account balances | Balance 0–100 per account |
| Step 8 | Identify training phase | Phase label |
| Step 9 | Check warnings and flags | Warning list |
| Step 10 | Apply readiness overlay | Readiness recommendation |
| Step 11 | Data sparsity audit | Confidence level + completeness score |
| Step 12 | Synthesise + generate output | Structured state object + narrative |

---

*CalorifyAI Recovery Engine Runbook — Complete Specification*
