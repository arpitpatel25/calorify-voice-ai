"""Precomputed pre-conversation context for voice sessions.

A user's pre-conversation context (the LLM-generated opener + question set
used at voice session start) is expensive — ~15-25s of LLM calls. This
module caches it in a per-user document and keeps it fresh via an
SQS-triggered worker, so session start reads a hot cache instead of
doing the compute inline.

Public API:
    CheckInContextOrchestrator — trigger async recomputes (idempotent).
    get_or_compute_context     — state-aware session-start helper.
"""

from calorify.app.check_in_context.orchestrator import CheckInContextOrchestrator
from calorify.app.check_in_context.service import get_or_compute_context

__all__ = ["CheckInContextOrchestrator", "get_or_compute_context"]
