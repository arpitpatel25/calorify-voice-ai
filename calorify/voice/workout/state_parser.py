"""Flat workout state parser — single source of truth for exercise parsing.

Parses the [[ EXERCISES ]] flat state format into structured data.
Used by responder.py (post-processing), engine.py (helpers), and harness.py.

The flat state format:
    [[ EXERCISES ]]
    > Bench Press (1/3 sets)
      set 1: 10 reps @ 80kg
    Overhead Press (0/3 sets)
    Squats (3/3 sets) [DONE]
      set 1: 8 reps @ 100kg
      set 2: 8 reps @ 100kg
      set 3: 8 reps @ 105kg
    Plank (60s)
    Face Pulls (0/3 sets) (added)
    Leg Press (skipped)

Markers:
    ">"       — current exercise (the one the user is working on)
    "[DONE]"  — completed exercise
    "(skipped)" — skipped exercise
    "(added)" — user-added (not from routine)
    "(N/M sets)" — N logged out of M target
    "(N sets)" — ambient mode, no target
    "(60s)" — duration-based exercise
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# Exercise header pattern — matches all formats:
#   "> Bench Press (1/3 sets of 10 reps @ 80kg) [DONE]"
#   "Bench Press (2 sets)"
#   "Plank (60s)"
#   "Leg Press (skipped)"
_HEADER_WITH_TARGET = re.compile(
    r"^(>\s*)?"           # optional ">" prefix
    r"(.+?)\s*"           # exercise name (non-greedy)
    r"\((\d+)/(\d+)\s+"   # (N/M
    r"sets?"              # "set" or "sets"
    r"([^)]*)\)"          # rest of parens content (reps, weight info)
    r"(.*)$"              # suffix ([DONE], (added), etc.)
)

_HEADER_AMBIENT = re.compile(
    r"^(>\s*)?"           # optional ">" prefix
    r"(.+?)\s*"           # exercise name
    r"\((\d+)\s+sets?\)"  # (N sets) — ambient, no target
    r"(.*)$"              # suffix
)

_HEADER_DURATION = re.compile(
    r"^(>\s*)?"           # optional ">" prefix
    r"(.+?)\s*"           # exercise name
    r"\(([^)]+)\)"        # (60s) or (2 minutes) etc.
    r"(.*)$"              # suffix
)

_HEADER_SKIPPED = re.compile(
    r"^(>\s*)?"           # optional ">" prefix
    r"(.+?)\s*"           # exercise name
    r"\(skipped\)"        # (skipped)
    r"(.*)$",             # suffix
    re.IGNORECASE,
)

_SET_LINE = re.compile(r"^\s*set\s+\d+", re.IGNORECASE)


@dataclass
class ParsedExercise:
    """A single exercise parsed from the flat state format."""

    line_index: int
    name: str
    displayed_sets: int = 0
    target_sets: int = 0
    is_current: bool = False
    is_done: bool = False
    is_skipped: bool = False
    is_added: bool = False
    is_duration: bool = False
    has_target: bool = True        # False for ambient mode (N sets) or duration
    duration_text: str = ""        # e.g. "60s" for duration-based
    set_line_indices: list[int] = field(default_factory=list)
    raw_line: str = ""

    @property
    def actual_sets(self) -> int:
        """Number of actual set lines found below this exercise."""
        return len(self.set_line_indices)

    @property
    def is_complete(self) -> bool:
        """Whether this exercise has met its target (or is explicitly [DONE])."""
        if self.is_done:
            return True
        if self.has_target and self.target_sets > 0:
            return self.actual_sets >= self.target_sets
        return False

    @property
    def is_incomplete(self) -> bool:
        """Exercise that still needs work (not done, not skipped)."""
        return not self.is_done and not self.is_skipped


def parse_exercise_list(state_text: str) -> list[ParsedExercise]:
    """Parse flat [[ EXERCISES ]] state into structured exercise data.

    Returns a list of ParsedExercise objects. Set lines are counted
    by scanning between exercise headers, so the count is always
    accurate regardless of what the LLM wrote for (N/M sets).
    """
    # Normalize malformed LLM output: "(N/ sets)" → "(N sets)" (ambient mode)
    state_text = re.sub(r"\((\d+)/\s+sets?\)", r"(\1 sets)", state_text)

    lines = state_text.split("\n")
    exercises: list[ParsedExercise] = []

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        # Skip the section header
        if re.match(r"\[\[.*\]\]", stripped, re.IGNORECASE):
            continue

        # Skip set lines (they'll be counted in a second pass)
        if _SET_LINE.match(stripped):
            continue

        # Try each header pattern
        ex = _try_parse_header(stripped, i)
        if ex:
            exercises.append(ex)

    # Second pass: count actual set lines between exercise headers
    for ei, ex in enumerate(exercises):
        start = ex.line_index + 1
        end = exercises[ei + 1].line_index if ei + 1 < len(exercises) else len(lines)
        for j in range(start, end):
            if _SET_LINE.match(lines[j].strip()):
                ex.set_line_indices.append(j)

    return exercises


def _try_parse_header(stripped: str, line_index: int) -> ParsedExercise | None:
    """Try to parse a line as an exercise header."""

    # 1. Targeted: "Exercise (N/M sets ...)"
    m = _HEADER_WITH_TARGET.match(stripped)
    if m:
        suffix = m.group(6).strip()
        return ParsedExercise(
            line_index=line_index,
            name=m.group(2).strip(),
            displayed_sets=int(m.group(3)),
            target_sets=int(m.group(4)),
            is_current=bool((m.group(1) or "").strip()),
            is_done="[done]" in suffix.lower(),
            is_added="(added)" in suffix.lower(),
            has_target=True,
            raw_line=stripped,
        )

    # 2. Skipped: "Exercise (skipped)"
    m = _HEADER_SKIPPED.match(stripped)
    if m:
        return ParsedExercise(
            line_index=line_index,
            name=m.group(2).strip(),
            is_current=bool((m.group(1) or "").strip()),
            is_skipped=True,
            has_target=False,
            raw_line=stripped,
        )

    # 3. Ambient: "Exercise (N sets)" — no target
    m = _HEADER_AMBIENT.match(stripped)
    if m:
        suffix = m.group(4).strip()
        return ParsedExercise(
            line_index=line_index,
            name=m.group(2).strip(),
            displayed_sets=int(m.group(3)),
            is_current=bool((m.group(1) or "").strip()),
            is_done="[done]" in suffix.lower(),
            is_added="(added)" in suffix.lower(),
            has_target=False,
            raw_line=stripped,
        )

    # 4. Duration: "Exercise (60s)" or "Exercise (2 minutes)"
    m = _HEADER_DURATION.match(stripped)
    if m:
        duration_content = m.group(3).strip()
        # Don't match if the content looks like sets (already handled above)
        if "set" in duration_content.lower():
            return None
        suffix = m.group(4).strip()
        return ParsedExercise(
            line_index=line_index,
            name=m.group(2).strip(),
            is_current=bool((m.group(1) or "").strip()),
            is_done="[done]" in suffix.lower(),
            is_duration=True,
            has_target=False,
            duration_text=duration_content,
            raw_line=stripped,
        )

    return None


def get_current_exercise_name(state_text: str) -> str | None:
    """Get the name of the current exercise (marked with ">")."""
    for ex in parse_exercise_list(state_text):
        if ex.is_current:
            return ex.name
    return None


def get_exercise_progress(state_text: str, routine_text: str = "") -> str:
    """Get a human-readable progress string for the current exercise.

    Used as classifier context so it knows where the user is in their workout.
    """
    exercises = parse_exercise_list(state_text)
    current = next((ex for ex in exercises if ex.is_current), None)

    if not current:
        return "(no exercise in progress)"

    if current.has_target and current.target_sets > 0:
        return (
            f"{current.name}: {current.actual_sets} of "
            f"{current.target_sets} sets logged"
        )
    elif current.actual_sets > 0:
        return f"{current.name}: {current.actual_sets} sets logged (no target)"
    else:
        return f"{current.name}: no sets yet"


def derive_sections(state_text: str) -> dict[str, str]:
    """Derive backward-compatible section dict from flat exercise list.

    Returns dict with keys: current_exercise, in_progress, completed, pending.
    Used by the eval harness assertion engine.
    """
    exercises = parse_exercise_list(state_text)
    lines = state_text.split("\n")

    current_exercise = ""
    in_progress_blocks: list[str] = []
    completed_blocks: list[str] = []
    pending_names: list[str] = []

    for ex in exercises:
        # Build the text block for this exercise (name + its set lines)
        set_texts = [lines[j].strip() for j in ex.set_line_indices]
        block = "\n".join([ex.name] + set_texts) if set_texts else ex.name

        if ex.is_current:
            current_exercise = ex.name

        if ex.is_done:
            completed_blocks.append(block)
        elif ex.is_skipped:
            pass  # Skipped exercises don't appear in derived sections
        elif ex.is_current or ex.actual_sets > 0:
            in_progress_blocks.append(block)
        else:
            pending_names.append(ex.name)

    return {
        "current_exercise": current_exercise,
        "in_progress": "\n".join(in_progress_blocks) if in_progress_blocks else "(none)",
        "completed": "\n".join(completed_blocks) if completed_blocks else "(none)",
        "pending": "\n".join(pending_names) if pending_names else "(none)",
    }
