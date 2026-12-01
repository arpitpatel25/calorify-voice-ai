"""Workout Speculation Cache — pre-classifies and pre-processes utterances.

At ~200ms silence on a partial transcript, speculatively:
1. Runs the classifier
2. Based on class:
   - SILENT_LOG → runs Logging LLM (gets updated state + response_text)
   - NEEDS_LLM → runs Conversation LLM (with read-only tools, safe to speculate)
   - FIXED_RESPONSE → parses pattern
   - IGNORE → nothing

All results are cached but NOT applied. On TurnCompleteEvent, if the
confirmed transcript matches the speculated one, the cached result is
used directly — saving one full classifier + handler round-trip.

Safe because:
- SILENT_LOG: state update cached but not applied until confirmed
- NEEDS_LLM: tools are read-only (DB queries), no side effects
- FIXED_RESPONSE: action not executed until confirmed
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from calorify.voice.workout.schemas import ClassificationType, ClassifierResult

logger = logging.getLogger(__name__)


def _normalize(text: str) -> str:
    """Normalize transcript for comparison."""
    return re.sub(r"[.,!?;:]+$", "", text.lower().strip())


@dataclass
class CachedResult:
    """Cached speculation result — applied only if transcript matches on confirmation."""

    transcript: str  # the transcript this was computed for
    classifier_result: ClassifierResult
    start_time: float

    # SILENT_LOG results
    logging_result: Optional[Any] = None  # LoggingResult object
    response_text: Optional[str] = None  # transition announcement or None

    # NEEDS_LLM results
    llm_response: Optional[str] = None  # spoken response text

    # FIXED_RESPONSE results
    fixed_result: Optional[Any] = None  # FixedResponseResult

    ready_time: float = 0.0


class WorkoutSpeculationCache:
    """Caches speculative classification + handler results for the workout engine.

    Used by the WorkoutEngine to skip the classifier + handler on confirmed
    transcripts that match the speculated partial transcript.
    """

    def __init__(self) -> None:
        self._cached: Optional[CachedResult] = None
        self._lock = asyncio.Lock()

    async def store(self, result: CachedResult) -> None:
        """Store a speculation result."""
        async with self._lock:
            result.ready_time = time.time()
            self._cached = result
            latency_ms = (result.ready_time - result.start_time) * 1000
            classes = [c.value for c in result.classifier_result.classes]
            logger.info(
                "[WORKOUT-SPECULATION] Cached: '%s' → %s (%.0fms)",
                result.transcript[:50],
                classes,
                latency_ms,
            )

    async def try_use(self, confirmed_transcript: str) -> Optional[CachedResult]:
        """Try to use a cached result for the confirmed transcript.

        Returns the cached result if the transcript matches, None otherwise.
        Clears the cache either way.
        """
        async with self._lock:
            cached = self._cached
            self._cached = None

            if cached is None:
                return None

            if _normalize(cached.transcript) == _normalize(confirmed_transcript):
                latency_saved = (time.time() - cached.start_time) * 1000
                logger.info(
                    "[WORKOUT-SPECULATION] Cache hit! Saved %.0fms",
                    latency_saved,
                )
                return cached

            logger.debug(
                "[WORKOUT-SPECULATION] Cache miss: '%s' != '%s'",
                cached.transcript[:30],
                confirmed_transcript[:30],
            )
            return None

    async def discard(self) -> None:
        """Discard any cached result (e.g. user continued speaking)."""
        async with self._lock:
            if self._cached:
                logger.debug("[WORKOUT-SPECULATION] Discarded")
                self._cached = None

    @property
    def has_cached(self) -> bool:
        return self._cached is not None
