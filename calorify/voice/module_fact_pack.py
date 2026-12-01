"""Responder fact-pack — curated module-memory projection for in-call use.

Tier 4 from ``docs/MEMORY_AND_CONTEXT_PIPELINE_AUDIT.md``.

Why this exists. Before this commit, ``PreConversationContext`` carried
``BriefFacts`` (a thin 6-field summary) and that was the only memory
context the responder ever saw mid-call. When the user asked something
that required underlying memory ("which intense leg workout?"), the
responder genuinely had no path to recover — the PRs, training streak,
caffeine templates, supplement templates, etc. all lived in module
memories that the question engine consumed upstream but the responder
never received.

This module defines a much richer projection (``ModuleFactPack``) plus
a pure-code builder (``build_module_fact_pack``) that takes the
already-fetched module memories + recent events and produces a compact
fact pack the responder can ground itself in. No LLM, no extra IO.

Token budget. Each per-module sub-pack caps the size of its lists
(top-N PRs, last-3 sessions, last-3 nights, etc.) so the whole pack
stays roughly ~2-3KB of text when rendered. Rendering for the system
prompt happens in ``prompt_builder.LAYER_5_MODULE_FACTS``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ----------------------------------------------------------------------
# Per-module pack schemas
# ----------------------------------------------------------------------


class TrainingPRFact(BaseModel):
    exercise_name: str
    weight_kg: Optional[float] = None  # None for bodyweight-only PRs
    reps: int
    achieved_at: Optional[str] = None  # ISO date (yyyy-mm-dd)


class TrainingSessionFact(BaseModel):
    date: str  # ISO date
    training_type: str  # strength | cardio | sport | mobility | mixed
    summary: str  # one-line digest, e.g. "Bench 80x7, Squat 100x5"


class TrainingFactPack(BaseModel):
    top_prs: list[TrainingPRFact] = Field(default_factory=list)
    recent_sessions: list[TrainingSessionFact] = Field(default_factory=list)
    current_streak: int = 0
    last_session_date: Optional[str] = None
    weekly_volume_avg_kg: Optional[float] = None


class SleepNightFact(BaseModel):
    date: str
    duration_hours: Optional[float] = None
    quality: Optional[str] = None


class SleepFactPack(BaseModel):
    recent_nights: list[SleepNightFact] = Field(default_factory=list)
    usual_bedtime: Optional[str] = None
    usual_wake_time: Optional[str] = None


class CaffeineTemplateFact(BaseModel):
    source: str
    usual_time: Optional[str] = None
    status: Optional[str] = None


class CaffeineFactPack(BaseModel):
    active_templates: list[CaffeineTemplateFact] = Field(default_factory=list)
    week_intake_count: Optional[int] = None  # events in last 7 days


class SupplementTemplateFact(BaseModel):
    name: str
    dose: Optional[str] = None
    usual_time: Optional[str] = None
    status: Optional[str] = None


class SupplementsFactPack(BaseModel):
    active_templates: list[SupplementTemplateFact] = Field(default_factory=list)


class NutritionFactPack(BaseModel):
    today_calories: Optional[int] = None
    today_protein_g: Optional[float] = None
    today_carbs_g: Optional[float] = None
    today_fat_g: Optional[float] = None
    active_template_names: list[str] = Field(default_factory=list)


class RecoveryActionFact(BaseModel):
    date: str
    modality: str
    duration_min: Optional[int] = None


class RecoveryFactPack(BaseModel):
    recent_actions: list[RecoveryActionFact] = Field(default_factory=list)


class AlcoholTemplateFact(BaseModel):
    drink_type: str
    usual_time: Optional[str] = None
    status: Optional[str] = None


class AlcoholFactPack(BaseModel):
    active_templates: list[AlcoholTemplateFact] = Field(default_factory=list)


class ModuleFactPack(BaseModel):
    """Top-level container — carried on PreConversationContext."""

    training: Optional[TrainingFactPack] = None
    sleep: Optional[SleepFactPack] = None
    caffeine: Optional[CaffeineFactPack] = None
    supplements: Optional[SupplementsFactPack] = None
    nutrition: Optional[NutritionFactPack] = None
    recovery: Optional[RecoveryFactPack] = None
    alcohol: Optional[AlcoholFactPack] = None

    def is_empty(self) -> bool:
        return all(
            getattr(self, f) is None
            for f in (
                "training",
                "sleep",
                "caffeine",
                "supplements",
                "nutrition",
                "recovery",
                "alcohol",
            )
        )


# ----------------------------------------------------------------------
# Caps
# ----------------------------------------------------------------------


TOP_PR_COUNT = 5
RECENT_SESSION_COUNT = 3
RECENT_NIGHT_COUNT = 3
RECENT_RECOVERY_ACTION_COUNT = 3
ACTIVE_TEMPLATE_CAP = 6


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _iso_date(value: Any) -> Optional[str]:
    """Coerce mongo/Pydantic-style date values to ISO yyyy-mm-dd, or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    s = str(value)
    return s[:10] if len(s) >= 10 else None


def _safe_get(obj: Any, attr: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


# ----------------------------------------------------------------------
# Per-module builders
# ----------------------------------------------------------------------


def _build_training_pack(memory: Any, events: list[dict]) -> Optional[TrainingFactPack]:
    if memory is None and not events:
        return None

    pack = TrainingFactPack()

    if memory is not None:
        pr_records = getattr(memory, "pr_records", None) or {}
        # Sort by volume descending — the highest-leverage PRs come first.
        prs_sorted = sorted(
            pr_records.values(),
            key=lambda p: float(getattr(p, "volume", 0) or 0),
            reverse=True,
        )[:TOP_PR_COUNT]
        pack.top_prs = [
            TrainingPRFact(
                exercise_name=str(getattr(p, "exercise_name", "?")),
                weight_kg=float(getattr(p, "weight_kg", 0) or 0) or None,
                reps=int(getattr(p, "reps", 0) or 0),
                achieved_at=_iso_date(getattr(p, "achieved_at", None)),
            )
            for p in prs_sorted
        ]

        streak = getattr(memory, "streak", None)
        if streak is not None:
            pack.current_streak = int(getattr(streak, "current_streak", 0) or 0)
            pack.last_session_date = _iso_date(getattr(streak, "last_session_date", None))

        baselines = getattr(memory, "baselines", None)
        if baselines is not None:
            wv = getattr(baselines, "weekly_volume_avg_kg", None)
            pack.weekly_volume_avg_kg = float(wv) if wv is not None else None

    for ev in (events or [])[:RECENT_SESSION_COUNT]:
        pack.recent_sessions.append(
            TrainingSessionFact(
                date=_iso_date(ev.get("event_date")) or "",
                training_type=str(ev.get("training_type") or "unknown"),
                summary=_training_session_summary(ev),
            )
        )

    return pack


def _training_session_summary(ev: dict) -> str:
    """One-line digest of a TrainingEvent for the responder.

    Tries to surface the most useful per-type signal. Falls back to type +
    duration if nothing structured is available.
    """
    bits: list[str] = []

    strength = ev.get("strength_data") or {}
    exercises = strength.get("exercises") or []
    if exercises:
        top = []
        for ex in exercises[:3]:
            name = str(ex.get("exercise_name") or ex.get("name") or "?")
            sets = ex.get("sets") or []
            if sets:
                # Pick the heaviest set
                best = max(
                    sets,
                    key=lambda s: float(s.get("weight_kg") or 0) * float(s.get("reps") or 0),
                )
                w = best.get("weight_kg")
                r = best.get("reps")
                if w and r:
                    top.append(f"{name} {int(r)}x{w}kg")
                elif r:
                    top.append(f"{name} {int(r)}r")
                else:
                    top.append(name)
            else:
                top.append(name)
        bits.append(", ".join(top))

    cardio = ev.get("cardio_data") or {}
    if cardio:
        activity = cardio.get("activity") or cardio.get("activity_type")
        duration = cardio.get("duration_minutes") or cardio.get("duration_min")
        if activity and duration:
            bits.append(f"{activity} {int(duration)}min")
        elif activity:
            bits.append(str(activity))

    if not bits:
        notes = ev.get("notes")
        if notes:
            bits.append(str(notes)[:80])
        else:
            bits.append(str(ev.get("training_type") or "session"))

    return "; ".join(bits)


def _build_sleep_pack(memory: Any, events: list[dict]) -> Optional[SleepFactPack]:
    if memory is None and not events:
        return None

    pack = SleepFactPack()

    for ev in (events or [])[:RECENT_NIGHT_COUNT]:
        pack.recent_nights.append(
            SleepNightFact(
                date=_iso_date(ev.get("event_date")) or "",
                duration_hours=_safe_float(ev.get("duration_hours")),
                quality=str(ev.get("quality") or "") or None,
            )
        )

    if memory is not None:
        templates = getattr(memory, "templates", None)
        if templates is not None:
            pack.usual_bedtime = _safe_str(getattr(templates, "usual_bedtime", None))
            pack.usual_wake_time = _safe_str(getattr(templates, "usual_wake_time", None))

    return pack


def _build_caffeine_pack(memory: Any, events: list[dict]) -> Optional[CaffeineFactPack]:
    if memory is None and not events:
        return None

    pack = CaffeineFactPack()
    if events:
        # Approximate last 7 days = first 7 events by recency (they were
        # fetched newest-first with a 14-day window upstream).
        pack.week_intake_count = sum(1 for _ in events[:7])

    if memory is not None:
        templates = getattr(memory, "templates", None)
        if templates is not None:
            for bucket_attr in ("morning_caffeine", "afternoon_caffeine", "evening_caffeine"):
                for habit in (getattr(templates, bucket_attr, None) or [])[:ACTIVE_TEMPLATE_CAP]:
                    status_val = _enum_value(getattr(habit, "status", None))
                    if status_val and status_val.lower() in ("lapsed", "fading"):
                        continue
                    source_val = _enum_value(getattr(habit, "source", None)) or "caffeine"
                    pack.active_templates.append(
                        CaffeineTemplateFact(
                            source=str(source_val),
                            usual_time=_safe_str(getattr(habit, "usual_time", None)),
                            status=status_val,
                        )
                    )
            pack.active_templates = pack.active_templates[:ACTIVE_TEMPLATE_CAP]

    return pack


def _build_supplements_pack(memory: Any, events: list[dict]) -> Optional[SupplementsFactPack]:
    if memory is None and not events:
        return None

    pack = SupplementsFactPack()

    if memory is not None:
        templates = getattr(memory, "templates", None)
        if templates is not None:
            usual = getattr(templates, "usual_supplements", None) or []
            for habit in usual[:ACTIVE_TEMPLATE_CAP]:
                status_val = _enum_value(getattr(habit, "status", None))
                if status_val and status_val.lower() in ("lapsed", "fading"):
                    continue
                pack.active_templates.append(
                    SupplementTemplateFact(
                        name=str(getattr(habit, "name", None) or "supplement"),
                        dose=_safe_str(getattr(habit, "dose", None)),
                        usual_time=_safe_str(getattr(habit, "usual_time", None)),
                        status=status_val,
                    )
                )

    return pack


def _build_nutrition_pack(memory: Any, events: list[dict]) -> Optional[NutritionFactPack]:
    if memory is None and not events:
        return None

    pack = NutritionFactPack()

    today = datetime.utcnow().date().isoformat()
    cal = 0
    protein = 0.0
    carbs = 0.0
    fat = 0.0
    have_today = False
    for ev in events or []:
        d = _iso_date(ev.get("event_date"))
        if d != today:
            continue
        have_today = True
        cal += int(ev.get("calories") or 0)
        protein += float(ev.get("protein_g") or 0)
        carbs += float(ev.get("carbs_g") or 0)
        fat += float(ev.get("fat_g") or 0)

    if have_today:
        pack.today_calories = cal or None
        pack.today_protein_g = round(protein, 1) or None
        pack.today_carbs_g = round(carbs, 1) or None
        pack.today_fat_g = round(fat, 1) or None

    if memory is not None:
        templates = getattr(memory, "templates", None) or {}
        names: list[str] = []
        if isinstance(templates, dict):
            for k in templates.keys():
                names.append(str(k))
        else:
            for k in getattr(templates, "model_fields", {}).keys():
                names.append(str(k))
        pack.active_template_names = names[:ACTIVE_TEMPLATE_CAP]

    return pack


def _build_recovery_pack(memory: Any, events: list[dict]) -> Optional[RecoveryFactPack]:
    if not events and memory is None:
        return None

    pack = RecoveryFactPack()
    for ev in (events or [])[:RECENT_RECOVERY_ACTION_COUNT]:
        pack.recent_actions.append(
            RecoveryActionFact(
                date=_iso_date(ev.get("event_date")) or "",
                modality=str(ev.get("modality") or ev.get("action_type") or "action"),
                duration_min=_safe_int(ev.get("duration_minutes") or ev.get("duration_min")),
            )
        )
    return pack


def _build_alcohol_pack(memory: Any, events: list[dict]) -> Optional[AlcoholFactPack]:
    if memory is None:
        return None

    pack = AlcoholFactPack()
    templates = getattr(memory, "templates", None)
    if templates is not None:
        habits = getattr(templates, "usual_drinks", None) or getattr(templates, "templates", None) or []
        for habit in (habits or [])[:ACTIVE_TEMPLATE_CAP]:
            status_val = _enum_value(getattr(habit, "status", None))
            if status_val and status_val.lower() in ("lapsed", "fading"):
                continue
            pack.active_templates.append(
                AlcoholTemplateFact(
                    drink_type=str(
                        _enum_value(getattr(habit, "drink_type", None))
                        or getattr(habit, "name", None)
                        or "drink"
                    ),
                    usual_time=_safe_str(getattr(habit, "usual_time", None)),
                    status=status_val,
                )
            )
    return pack if pack.active_templates else None


# ----------------------------------------------------------------------
# Small typed coercers
# ----------------------------------------------------------------------


def _enum_value(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


def _safe_str(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    return str(value)


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> Optional[int]:
    try:
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------
# Top-level builder
# ----------------------------------------------------------------------


def build_module_fact_pack(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict]],
) -> ModuleFactPack:
    """Project module memories + recent events into the responder fact pack.

    ``module_memories`` is keyed on ``ModuleName`` (enum) — same shape as
    what ``_fetch_module_memories`` returns. ``recent_events`` is keyed
    on collection name (``TrainingEvent``, ``SleepEvent`` etc.).

    Any sub-pack returns ``None`` when it has nothing useful to surface,
    so the rendered prompt section stays small for new / inactive users.
    """
    def _find(name: str):
        for k, v in module_memories.items():
            key = getattr(k, "value", str(k))
            if key == name:
                return v
        return None

    return ModuleFactPack(
        training=_build_training_pack(
            _find("training"), recent_events.get("TrainingEvent", []),
        ),
        sleep=_build_sleep_pack(
            _find("sleep"), recent_events.get("SleepEvent", []),
        ),
        caffeine=_build_caffeine_pack(
            _find("caffeine"), recent_events.get("CaffeineEvent", []),
        ),
        supplements=_build_supplements_pack(
            _find("supplements"), recent_events.get("SupplementsEvent", []),
        ),
        nutrition=_build_nutrition_pack(
            _find("nutrition"), recent_events.get("CalorieEvent", []),
        ),
        recovery=_build_recovery_pack(
            _find("recovery"), recent_events.get("RecoveryActionEvent", []),
        ),
        alcohol=_build_alcohol_pack(
            _find("alcohol"), recent_events.get("AlcoholEvent", []),
        ),
    )


# ----------------------------------------------------------------------
# Prompt rendering
# ----------------------------------------------------------------------


def render_fact_pack_for_prompt(pack: Optional[ModuleFactPack]) -> str:
    """Render the fact pack as a system-prompt section.

    Returns an empty string when there's nothing to surface. The format
    is intentionally compact — short lines, no markdown — so it stays
    legible in the responder's token budget.
    """
    if pack is None or pack.is_empty():
        return ""

    lines: list[str] = ["USER FACTS (use to ground follow-ups):"]

    if pack.training is not None:
        t = pack.training
        bits: list[str] = []
        if t.current_streak:
            bits.append(f"streak {t.current_streak}d")
        if t.last_session_date:
            bits.append(f"last session {t.last_session_date}")
        if t.weekly_volume_avg_kg:
            bits.append(f"weekly vol avg {int(t.weekly_volume_avg_kg)}kg")
        meta = ", ".join(bits) if bits else "no recent training"
        lines.append(f"- Training: {meta}")
        if t.top_prs:
            pr_strs = [
                f"{pr.exercise_name} "
                + (f"{int(pr.weight_kg)}kg×{pr.reps}" if pr.weight_kg else f"BW×{pr.reps}")
                + (f" ({pr.achieved_at})" if pr.achieved_at else "")
                for pr in t.top_prs
            ]
            lines.append(f"    PRs: {', '.join(pr_strs)}")
        if t.recent_sessions:
            sess_strs = [f"{s.date} {s.training_type}: {s.summary}" for s in t.recent_sessions]
            lines.append(f"    Recent: {' | '.join(sess_strs)}")

    if pack.sleep is not None:
        s = pack.sleep
        bits = []
        if s.usual_bedtime:
            bits.append(f"usually bed {s.usual_bedtime}")
        if s.usual_wake_time:
            bits.append(f"wake {s.usual_wake_time}")
        meta = ", ".join(bits) if bits else "no schedule on file"
        lines.append(f"- Sleep: {meta}")
        if s.recent_nights:
            night_strs = []
            for n in s.recent_nights:
                bits2 = [n.date]
                if n.duration_hours is not None:
                    bits2.append(f"{n.duration_hours:g}h")
                if n.quality:
                    bits2.append(n.quality)
                night_strs.append(" ".join(bits2))
            lines.append(f"    Recent nights: {' | '.join(night_strs)}")

    if pack.caffeine is not None:
        c = pack.caffeine
        bits = []
        if c.week_intake_count is not None:
            bits.append(f"{c.week_intake_count} drinks in last 7d")
        if c.active_templates:
            tmpl_strs = [
                f"{t.source}" + (f" @ {t.usual_time}" if t.usual_time else "")
                + (f" ({t.status})" if t.status else "")
                for t in c.active_templates
            ]
            bits.append("active: " + ", ".join(tmpl_strs))
        if bits:
            lines.append(f"- Caffeine: {'; '.join(bits)}")

    if pack.supplements is not None and pack.supplements.active_templates:
        tmpl_strs = [
            f"{t.name}" + (f" {t.dose}" if t.dose else "") + (f" @ {t.usual_time}" if t.usual_time else "")
            for t in pack.supplements.active_templates
        ]
        lines.append(f"- Supplements: {', '.join(tmpl_strs)}")

    if pack.nutrition is not None:
        n = pack.nutrition
        bits = []
        if n.today_calories is not None:
            bits.append(f"today {n.today_calories} kcal")
        if n.today_protein_g is not None:
            bits.append(f"{n.today_protein_g:g}g P")
        if n.today_carbs_g is not None:
            bits.append(f"{n.today_carbs_g:g}g C")
        if n.today_fat_g is not None:
            bits.append(f"{n.today_fat_g:g}g F")
        if n.active_template_names:
            bits.append("templates: " + ", ".join(n.active_template_names))
        if bits:
            lines.append(f"- Nutrition: {'; '.join(bits)}")

    if pack.recovery is not None and pack.recovery.recent_actions:
        act_strs = [
            f"{a.date} {a.modality}" + (f" {a.duration_min}min" if a.duration_min else "")
            for a in pack.recovery.recent_actions
        ]
        lines.append(f"- Recovery: {' | '.join(act_strs)}")

    if pack.alcohol is not None and pack.alcohol.active_templates:
        tmpl_strs = [
            f"{t.drink_type}" + (f" @ {t.usual_time}" if t.usual_time else "")
            + (f" ({t.status})" if t.status else "")
            for t in pack.alcohol.active_templates
        ]
        lines.append(f"- Alcohol: {', '.join(tmpl_strs)}")

    return "\n".join(lines)
