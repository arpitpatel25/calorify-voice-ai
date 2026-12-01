"""Fixed Response handler — deterministic actions with template responses.

Handles FIXED_RESPONSE utterances: start_timer, cancel_timer,
start_stopwatch, stop_stopwatch. No LLM needed — the action and
response template are determined from the utterance using simple
pattern matching.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from calorify.voice.workout.schemas import FixedResponseAction, FixedResponseResult

logger = logging.getLogger(__name__)

# Pattern → (action, param_extractor)
# Patterns are checked in order, first match wins
_PATTERNS: list[tuple[re.Pattern, FixedResponseAction, str]] = [
    # Cancel timer (must come BEFORE timer start patterns)
    (re.compile(r"cancel\s+(?:the\s+)?timer", re.I), FixedResponseAction.CANCEL_TIMER, "none"),
    (re.compile(r"(?:stop|forget|kill)\s+(?:the\s+)?timer", re.I), FixedResponseAction.CANCEL_TIMER, "none"),
    # Stopwatch patterns (must come before generic "stop" pattern)
    (re.compile(r"(?:start|begin)\s+(?:a\s+)?(?:the\s+)?stopwatch", re.I), FixedResponseAction.START_STOPWATCH, "none"),
    (re.compile(r"(?:stop|end)\s+(?:the\s+)?stopwatch", re.I), FixedResponseAction.STOP_STOPWATCH, "none"),
    # Timer patterns
    (re.compile(r"(?:start|set)\s+(?:a\s+)?(\d+)\s*(?:min(?:ute)?s?)\s*timer", re.I), FixedResponseAction.START_TIMER, "minutes"),
    (re.compile(r"(?:start|set)\s+(?:a\s+)?timer\s+(?:for\s+)?(\d+)\s*(?:min(?:ute)?s?)", re.I), FixedResponseAction.START_TIMER, "minutes"),
    (re.compile(r"(\d+)\s*(?:min(?:ute)?s?)\s*timer", re.I), FixedResponseAction.START_TIMER, "minutes"),
    (re.compile(r"(?:start|set)\s+(?:a\s+)?(\d+)\s*(?:sec(?:ond)?s?)\s*timer", re.I), FixedResponseAction.START_TIMER, "seconds"),
    (re.compile(r"(?:start|set)\s+(?:a\s+)?timer\s+(?:for\s+)?(\d+)\s*(?:sec(?:ond)?s?)?", re.I), FixedResponseAction.START_TIMER, "seconds"),
    (re.compile(r"(\d+)\s*(?:sec(?:ond)?s?)\s*timer", re.I), FixedResponseAction.START_TIMER, "seconds"),
    # Bare number + seconds/minutes (e.g. "45 seconds", "2 minutes")
    (re.compile(r"^(\d+)\s*(?:sec(?:ond)?s?)\.?\s*$", re.I), FixedResponseAction.START_TIMER, "seconds"),
    (re.compile(r"^(\d+)\s*(?:min(?:ute)?s?)\.?\s*$", re.I), FixedResponseAction.START_TIMER, "minutes"),
    # Just "timer" with no number
    (re.compile(r"^timer\.?\s*$", re.I), FixedResponseAction.START_TIMER, "default_60"),
    # Bare "go" / "stop" for stopwatch
    (re.compile(r"^go\.?$", re.I), FixedResponseAction.START_STOPWATCH, "none"),
    (re.compile(r"^stop\.?$", re.I), FixedResponseAction.STOP_STOPWATCH, "none"),
]

# Response templates
_TEMPLATES: dict[FixedResponseAction, str] = {
    FixedResponseAction.START_TIMER: "{minutes} {unit}, starting now.",
    FixedResponseAction.CANCEL_TIMER: "Timer cancelled.",
    FixedResponseAction.START_STOPWATCH: None,  # beep only
    FixedResponseAction.STOP_STOPWATCH: "{elapsed} seconds.",
    FixedResponseAction.PLAY_SOUND: None,  # beep only
}


class FixedResponseHandler:
    """Parses FIXED_RESPONSE utterances and returns action + template."""

    def parse(self, utterance: str) -> Optional[FixedResponseResult]:
        """Parse an utterance into a fixed response action.

        Returns None if no pattern matches (shouldn't happen if
        classifier is correct, but defensive).
        """
        text = utterance.strip()

        for pattern, action, param_type in _PATTERNS:
            match = pattern.search(text)
            if not match:
                continue

            params: dict = {}
            spoken: Optional[str] = None

            if action == FixedResponseAction.START_TIMER:
                if param_type == "minutes":
                    minutes = int(match.group(1))
                    params["seconds"] = minutes * 60
                    spoken = f"{minutes} {'minute' if minutes == 1 else 'minutes'}, starting now."
                elif param_type == "seconds":
                    seconds = int(match.group(1))
                    params["seconds"] = seconds
                    spoken = f"{seconds} seconds, starting now."
                elif param_type == "default_60":
                    params["seconds"] = 60
                    spoken = "1 minute, starting now."

            elif action == FixedResponseAction.CANCEL_TIMER:
                spoken = "Timer cancelled."

            elif action == FixedResponseAction.STOP_STOPWATCH:
                # elapsed will be filled by the engine after reading stopwatch state
                spoken = None  # engine fills this

            result = FixedResponseResult(
                action=action,
                params=params,
                spoken_template=spoken,
            )
            logger.info(
                "[FIXED-RESPONSE] '%s' → %s params=%s",
                text[:60],
                action.value,
                params,
            )
            return result

        logger.warning("[FIXED-RESPONSE] No pattern matched: '%s'", text[:60])
        return None
