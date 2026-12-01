"""
Time override for local testing.

Patches datetime.now() across the codebase so the pre-conversation
engine and question generator think it's a specific time of day.

Usage:
    from calorify.voice.tests.interactive.time_override import install_time_override
    install_time_override("2026-03-10T08:00:00", timezone="Asia/Kolkata")
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional
from unittest.mock import patch

_patches: list = []


def install_time_override(
    time_str: str,
    timezone: str = "Asia/Kolkata",
) -> _dt.datetime:
    """Install a global datetime.now() override.

    Args:
        time_str: ISO format time string, e.g. "2026-03-10T08:00:00"
        timezone: IANA timezone for the fake time (default: Asia/Kolkata)

    Returns:
        The fake datetime (UTC) that will be returned by datetime.now(tz=utc).
    """
    import zoneinfo

    tz = zoneinfo.ZoneInfo(timezone)
    # Parse as local time in the given timezone
    naive = _dt.datetime.fromisoformat(time_str)
    local_time = naive.replace(tzinfo=tz)
    utc_time = local_time.astimezone(_dt.timezone.utc)

    # Store the original datetime class
    _OrigDatetime = _dt.datetime

    class FakeDatetime(_OrigDatetime):
        @classmethod
        def now(cls, tz=None):
            if tz is not None:
                return utc_time.astimezone(tz)
            return utc_time.replace(tzinfo=None)

        @classmethod
        def utcnow(cls):
            return utc_time.replace(tzinfo=None)

    # Patch datetime in all the modules that use it
    modules_to_patch = [
        "calorify.voice.pre_conversation_context",
        "calorify.voice.question_engine.shared_context",
        "calorify.voice.question_engine.memory_followups",
        "calorify.voice.question_engine.module_questions.training",
        "calorify.voice.question_engine.module_questions.alcohol",
        "calorify.voice.question_engine.module_questions.caffeine",
        "calorify.voice.prompt_builder",
    ]

    for mod in modules_to_patch:
        try:
            p = patch(f"{mod}.datetime", FakeDatetime)
            p.start()
            _patches.append(p)
        except Exception:
            pass  # Module may not be imported yet, that's ok

    # Also patch the datetime module itself for any new imports
    p = patch("datetime.datetime", FakeDatetime)
    p.start()
    _patches.append(p)

    print(f"  Time override installed: {local_time.strftime('%Y-%m-%d %H:%M %Z')} "
          f"(UTC: {utc_time.strftime('%H:%M')})")
    return utc_time


def remove_time_override() -> None:
    """Remove all time override patches."""
    for p in _patches:
        p.stop()
    _patches.clear()
