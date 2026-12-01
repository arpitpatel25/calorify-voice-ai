"""Noise filtering utilities for STT output.

Background noise (gym machines, traffic, etc.) gets transcribed as parenthesized
annotations like "(machine whirring)" or "(engine revving)". These waste classifier
API calls and can cause false barge-in. Strip them as early as possible.
"""

from __future__ import annotations

import re

# Known noise keywords — conservative list to avoid stripping real parentheticals.
_NOISE_KEYWORDS = (
    "whirring",
    "revving",
    "humming",
    "buzzing",
    "click",
    "clicking",
    "beep",
    "beeping",
    "roaring",
    "rumbling",
    "clanking",
    "clanging",
    "rattling",
    "hissing",
    "droning",
    "thumping",
    "grinding",
    "squeaking",
    "noise",
    "static",
    "silence",
    "background noise",
    "ambient noise",
    "engine noise",
    "machine noise",
    "wind noise",
    "music playing",
    "music",
    "indistinct chatter",
    "unintelligible",
    "inaudible",
)

# Matches "(machine whirring)", "(engine revving)", etc.
# Pattern: open-paren, optional words, a noise keyword, optional words, close-paren
_NOISE_PATTERN = re.compile(
    r"\(\s*(?:\w+\s+)*?(?:" + "|".join(re.escape(k) for k in _NOISE_KEYWORDS) + r")(?:\s+\w+)*?\s*\)",
    re.IGNORECASE,
)


def strip_noise_annotations(text: str) -> str:
    """Remove parenthesized noise annotations from STT text.

    Examples:
        "(machine whirring) done with the first set (engine noise)"
        → "done with the first set"
    """
    cleaned = _NOISE_PATTERN.sub("", text)
    # Collapse multiple spaces left by removal
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def is_noise_only(text: str) -> bool:
    """Return True if text is empty or contains only noise annotations."""
    return not strip_noise_annotations(text)
