"""
Training analytics helpers — aggregate TrainingEvents into the shapes
the Analytics tab expects.

All functions take a list of TrainingEvent docs (already fetched from
Mongo) so the endpoint can fetch once and pass the same list to every
helper. Client-side computation for chart rendering stays on the
frontend (axis formatting, tooltips). Backend does aggregation +
trend detection + muscle mapping.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from calorify.api.utils.workout_helpers import (
    DISPLAY_GROUPS,
    _fuzzy_match_exercise,
    _normalize_exercise_name,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Period resolution
# ---------------------------------------------------------------------------


PERIOD_DAYS = {
    "4w": 28,
    "8w": 56,
    "12w": 84,
    "6m": 182,
    "1y": 365,
}


def resolve_period_days(period: str) -> int:
    return PERIOD_DAYS.get(period, 28)


# ---------------------------------------------------------------------------
# Helpers for extracting volume / best set from a TrainingEvent doc
# ---------------------------------------------------------------------------


def _event_total_volume_kg(event: dict) -> float:
    """Read pre-computed volume OR fall back to summing sets."""
    strength = event.get("strength_data") or {}
    pre = strength.get("total_volume_kg")
    if pre is not None:
        try:
            return float(pre)
        except (TypeError, ValueError):
            pass

    total = 0.0
    for ex in strength.get("exercises") or []:
        for s in ex.get("sets") or []:
            w = s.get("weight_kg") or 0
            r = s.get("reps") or 0
            try:
                total += float(w or 0) * float(r or 0)
            except (TypeError, ValueError):
                continue
    return total


def _event_best_set_for_exercise(
    event: dict, exercise_name: str,
) -> Optional[dict]:
    """Return {weight_kg, reps, volume, total_sets, total_volume} for the
    best set of *exercise_name* within this event, or None if the event
    doesn't contain a matching exercise with a weight+reps set."""
    target = _normalize_exercise_name(exercise_name)
    strength = event.get("strength_data") or {}

    for ex in strength.get("exercises") or []:
        name = _normalize_exercise_name(ex.get("exercise_name", ""))
        if target not in name and name not in target:
            continue

        sets = ex.get("sets") or []
        best_w = 0.0
        best_r = 0
        best_vol = 0.0
        total_vol = 0.0
        for s in sets:
            w = float(s.get("weight_kg") or 0)
            r = int(s.get("reps") or 0)
            v = w * r
            total_vol += v
            if v > best_vol:
                best_vol = v
                best_w = w
                best_r = r
        if best_vol > 0:
            return {
                "best_weight_kg": best_w,
                "best_reps_at_weight": best_r,
                "total_sets": len(sets),
                "total_volume_kg": total_vol,
                "estimated_1rm": best_w * (1 + best_r / 30.0),
            }
    return None


# ---------------------------------------------------------------------------
# Section 1: Weekly volume trend
# ---------------------------------------------------------------------------


def weekly_volume_trend(
    events: list[dict],
    period_days: int,
) -> dict[str, Any]:
    """Bucket events into ISO weeks, sum volume + count sessions + avg RPE.

    Returns {"weeks": [...], "trend": str, "period_total_volume": float,
    "period_avg_weekly_volume": float}.
    """
    weeks: dict[str, dict] = {}

    for ev in events:
        ed = ev.get("event_date")
        if not isinstance(ed, datetime):
            continue
        # ISO week tag like "2026-W11"
        iso_year, iso_week, _ = ed.isocalendar()
        key = f"{iso_year}-W{iso_week:02d}"

        bucket = weeks.setdefault(key, {
            "week": key,
            "total_volume_kg": 0.0,
            "session_count": 0,
            "_rpe_sum": 0,
            "_rpe_count": 0,
        })
        bucket["total_volume_kg"] += _event_total_volume_kg(ev)
        bucket["session_count"] += 1
        if ev.get("rpe") is not None:
            try:
                bucket["_rpe_sum"] += int(ev["rpe"])
                bucket["_rpe_count"] += 1
            except (TypeError, ValueError):
                pass

    # Sort chronologically + attach avg_rpe
    sorted_weeks = sorted(weeks.values(), key=lambda w: w["week"])
    for w in sorted_weeks:
        n = w.pop("_rpe_count")
        s = w.pop("_rpe_sum")
        w["avg_rpe"] = round(s / n, 1) if n > 0 else None
        w["total_volume_kg"] = round(w["total_volume_kg"], 1)

    # Trend — first half vs second half
    trend = "insufficient_data"
    if len(sorted_weeks) >= 2:
        mid = len(sorted_weeks) // 2
        first_avg = sum(w["total_volume_kg"] for w in sorted_weeks[:mid]) / max(mid, 1)
        second_avg = sum(w["total_volume_kg"] for w in sorted_weeks[mid:]) / max(
            len(sorted_weeks) - mid, 1,
        )
        if first_avg == 0 and second_avg == 0:
            trend = "stable"
        elif first_avg == 0:
            trend = "increasing"
        else:
            delta_pct = (second_avg - first_avg) / first_avg
            if delta_pct > 0.05:
                trend = "increasing"
            elif delta_pct < -0.05:
                trend = "decreasing"
            else:
                trend = "stable"

    total = round(sum(w["total_volume_kg"] for w in sorted_weeks), 1)
    avg = round(total / len(sorted_weeks), 1) if sorted_weeks else 0.0

    return {
        "weeks": sorted_weeks,
        "trend": trend,
        "period_total_volume": total,
        "period_avg_weekly_volume": avg,
    }


# ---------------------------------------------------------------------------
# Section 2: Training frequency heatmap
# ---------------------------------------------------------------------------


def training_frequency(
    events: list[dict],
    period_days: int,
    user_tz_name: str = "UTC",
) -> dict[str, Any]:
    """Per-day activity summary + streaks + consistency."""
    from zoneinfo import ZoneInfo

    try:
        tz = ZoneInfo(user_tz_name)
    except Exception:
        tz = ZoneInfo("UTC")

    days: dict[str, dict] = {}
    for ev in events:
        ed = ev.get("event_date")
        if not isinstance(ed, datetime):
            continue
        if ed.tzinfo is None:
            ed = ed.replace(tzinfo=timezone.utc)
        local_date = ed.astimezone(tz).date().isoformat()

        bucket = days.setdefault(local_date, {
            "date": local_date,
            "sessions": 0,
            "_max_rpe": 0,
            "training_types": set(),
            "total_duration_minutes": 0,
        })
        bucket["sessions"] += 1
        if ev.get("rpe") is not None:
            try:
                bucket["_max_rpe"] = max(bucket["_max_rpe"], int(ev["rpe"]))
            except (TypeError, ValueError):
                pass
        if ev.get("training_type"):
            bucket["training_types"].add(ev["training_type"])
        if ev.get("duration_minutes") is not None:
            try:
                bucket["total_duration_minutes"] += int(ev["duration_minutes"])
            except (TypeError, ValueError):
                pass

    # Build output with intensity labels
    out_days = []
    for d in sorted(days.values(), key=lambda d: d["date"]):
        max_rpe = d.pop("_max_rpe")
        if max_rpe >= 8:
            intensity = "high"
        elif max_rpe >= 6:
            intensity = "moderate"
        elif max_rpe > 0:
            intensity = "light"
        else:
            intensity = "unknown"
        d["intensity"] = intensity
        d["max_rpe"] = max_rpe if max_rpe > 0 else None
        d["training_types"] = sorted(d["training_types"])
        out_days.append(d)

    training_days_count = len(out_days)
    consistency_pct = (
        round(training_days_count / period_days * 100) if period_days else 0
    )
    avg_sessions_per_week = round(
        (sum(d["sessions"] for d in out_days) / max(period_days / 7, 1)), 1,
    )

    # Current streak — trailing from today backwards
    today = datetime.now(tz).date()
    current_streak = 0
    check = today
    training_day_set = {d["date"] for d in out_days}
    if training_day_set:
        # Allow starting from today OR yesterday (today may not have happened yet)
        latest_training = max(date.fromisoformat(d) for d in training_day_set)
        if latest_training == today:
            check = today
        elif latest_training == today - timedelta(days=1):
            check = today - timedelta(days=1)
        else:
            check = None

        if check is not None:
            while check.isoformat() in training_day_set:
                current_streak += 1
                check -= timedelta(days=1)

    return {
        "days": out_days,
        "training_days_count": training_days_count,
        "total_days_in_period": period_days,
        "consistency_percentage": consistency_pct,
        "current_streak": current_streak,
        "avg_sessions_per_week": avg_sessions_per_week,
    }


# ---------------------------------------------------------------------------
# Section 3: Progressive overload — per exercise
# ---------------------------------------------------------------------------


def progressive_overload(
    events: list[dict],
    exercise_name: str,
) -> dict[str, Any]:
    """Time series of best-set data for one exercise."""
    points: list[dict] = []
    for ev in events:
        ed = ev.get("event_date")
        if not isinstance(ed, datetime):
            continue
        best = _event_best_set_for_exercise(ev, exercise_name)
        if not best:
            continue
        points.append({
            "date": ed.isoformat(),
            "best_weight_kg": round(best["best_weight_kg"], 1),
            "best_reps_at_weight": best["best_reps_at_weight"],
            "total_sets": best["total_sets"],
            "total_volume_kg": round(best["total_volume_kg"], 1),
            "estimated_1rm": round(best["estimated_1rm"], 1),
            "rpe": ev.get("rpe"),
        })

    # Sort chronologically
    points.sort(key=lambda p: p["date"])

    # Progression label
    progression = "insufficient_data"
    if len(points) >= 3:
        first = points[0]["best_weight_kg"]
        last = points[-1]["best_weight_kg"]
        if first > 0:
            delta_pct = (last - first) / first
            if delta_pct > 0.03:
                progression = "increasing"
            elif delta_pct < -0.03:
                progression = "decreasing"
            else:
                progression = "stable"

    return {
        "exercise_name": exercise_name,
        "data_points": points,
        "progression": progression,
        "total_sessions": len(points),
    }


# ---------------------------------------------------------------------------
# Section 4: Muscle group balance (radar)
# ---------------------------------------------------------------------------


def muscle_group_balance(
    events: list[dict],
    period_days: int,
    all_events: Optional[list[dict]] = None,
) -> dict[str, Any]:
    """Current vs previous period muscle distribution.

    If ``all_events`` is supplied, it's used for the previous-period
    lookup (events older than ``period_days`` ago). Otherwise the
    previous period is returned as zeros.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days * 2)
    prev_cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    def _aggregate(evs: list[dict]) -> dict[str, float]:
        raw: dict[str, float] = {}
        for ev in evs:
            strength = ev.get("strength_data") or {}
            for ex in strength.get("exercises") or []:
                name = ex.get("exercise_name", "")
                # Compute exercise volume
                ex_vol = 0.0
                for s in ex.get("sets") or []:
                    w = float(s.get("weight_kg") or 0)
                    r = float(s.get("reps") or 0)
                    if w > 0:
                        ex_vol += w * r
                    else:
                        ex_vol += r * 10  # bodyweight proxy
                if ex_vol <= 0:
                    continue
                split = _fuzzy_match_exercise(name)
                for muscle, prop in split.items():
                    raw[muscle] = raw.get(muscle, 0) + ex_vol * prop
        # Aggregate into display groups + normalize
        display = {}
        for group, raw_names in DISPLAY_GROUPS.items():
            display[group] = sum(raw.get(n, 0) for n in raw_names)
        max_val = max(display.values()) if display else 0
        if max_val > 0:
            return {k: round(v / max_val * 100) for k, v in display.items()}
        return {k: 0 for k in display}

    current = _aggregate(events)

    previous: dict[str, int] = {k: 0 for k in DISPLAY_GROUPS}
    if all_events:
        prev_events = [
            ev for ev in all_events
            if isinstance(ev.get("event_date"), datetime)
            and cutoff <= ev["event_date"] < prev_cutoff
        ]
        previous = _aggregate(prev_events)

    imbalances: list[str] = []
    for group, value in current.items():
        if value > 0 and value < 40:
            imbalances.append(f"{group} is undertrained ({value}% of max)")

    return {
        "current_period": current,
        "previous_period": previous,
        "imbalances": imbalances,
    }


# ---------------------------------------------------------------------------
# Section 5: PR Board (uses TrainingMemory.pr_records dict)
# ---------------------------------------------------------------------------


def pr_board(memory_doc: Optional[dict]) -> dict[str, Any]:
    """Read the cached pr_records dict from TrainingMemory + format for UI."""
    if not memory_doc:
        return {"prs": [], "total_exercises_tracked": 0}

    pr_records = (memory_doc.get("pr_records") or {})
    out: list[dict] = []
    now = datetime.now(timezone.utc)

    for _normalized, pr in pr_records.items():
        achieved_at_raw = pr.get("achieved_at")
        if isinstance(achieved_at_raw, datetime):
            achieved_at = achieved_at_raw
            if achieved_at.tzinfo is None:
                achieved_at = achieved_at.replace(tzinfo=timezone.utc)
        elif isinstance(achieved_at_raw, str):
            try:
                achieved_at = datetime.fromisoformat(
                    achieved_at_raw.replace("Z", "+00:00"),
                )
            except ValueError:
                achieved_at = now
        else:
            achieved_at = now

        days_ago = (now - achieved_at).days
        out.append({
            "exercise_name": pr.get("exercise_name", ""),
            "weight_kg": pr.get("weight_kg"),
            "reps": pr.get("reps"),
            "volume": pr.get("volume"),
            "estimated_1rm": pr.get("estimated_1rm"),
            "date": achieved_at.isoformat(),
            "days_ago": days_ago,
        })

    out.sort(key=lambda p: p.get("days_ago", 0))

    return {
        "prs": out,
        "total_exercises_tracked": len(out),
    }


# ---------------------------------------------------------------------------
# Section 6: Session quality trend (from Conversation.performance_summary)
# ---------------------------------------------------------------------------


QUALITY_NUMERIC = {
    "intentional_light": 0,
    "below_normal": 1,
    "normal": 2,
    "strong": 3,
}


def session_quality_trend(conversations: list[dict]) -> dict[str, Any]:
    """Build the quality trend from post-workout conversations.

    Input is a list of Conversation docs with performance_summary set.
    """
    points: list[dict] = []
    counts = {"strong": 0, "normal": 0, "below_normal": 0, "intentional_light": 0}

    for conv in conversations:
        perf = conv.get("performance_summary") or {}
        quality = perf.get("session_quality")
        if not quality:
            continue
        started = conv.get("started_at")
        if not isinstance(started, datetime):
            continue
        counts[quality] = counts.get(quality, 0) + 1
        points.append({
            "date": started.isoformat(),
            "session_quality": quality,
            "quality_numeric": QUALITY_NUMERIC.get(quality, 2),
            "key_observation": perf.get("key_observation"),
        })

    points.sort(key=lambda p: p["date"])

    # Trend over first half vs second half
    trend = "insufficient_data"
    if len(points) >= 4:
        mid = len(points) // 2
        first = sum(p["quality_numeric"] for p in points[:mid]) / mid
        second = sum(p["quality_numeric"] for p in points[mid:]) / (len(points) - mid)
        if second > first + 0.3:
            trend = "improving"
        elif second < first - 0.3:
            trend = "declining"
        else:
            trend = "stable"

    return {
        "data_points": points,
        "trend": trend,
        "quality_counts": counts,
        "total_sessions": len(points),
    }


# ---------------------------------------------------------------------------
# Exercise list — for the progressive overload dropdown
# ---------------------------------------------------------------------------


def exercise_list(events: list[dict]) -> list[dict]:
    """Return {exercise_name, times_performed, last_done} sorted by
    frequency descending."""
    by_name: dict[str, dict] = {}
    for ev in events:
        ed = ev.get("event_date")
        strength = ev.get("strength_data") or {}
        for ex in strength.get("exercises") or []:
            raw_name = ex.get("exercise_name", "")
            if not raw_name:
                continue
            # Keep first-seen display casing
            key = _normalize_exercise_name(raw_name)
            bucket = by_name.setdefault(key, {
                "exercise_name": raw_name.strip(),
                "times_performed": 0,
                "last_done": None,
            })
            bucket["times_performed"] += 1
            if isinstance(ed, datetime):
                if bucket["last_done"] is None or ed > bucket["last_done"]:
                    bucket["last_done"] = ed

    out = list(by_name.values())
    for b in out:
        if isinstance(b["last_done"], datetime):
            b["last_done"] = b["last_done"].isoformat()
    out.sort(key=lambda b: b["times_performed"], reverse=True)
    return out
