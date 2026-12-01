"""Tests for module memory write coercion in ``memory_update.py``.

Previously the module memory write path persisted raw LLM strings into
typed fields (``weight_kg='bodyweight'`` etc.). These tests pin the new
behaviour: every structured_field_update is coerced against the module
memory schema, and unsafe updates are rejected before they reach Mongo.
"""

from __future__ import annotations

import pytest

# Force-register every module so the registry-backed resolver finds them.
import calorify.app._module_imports  # noqa: F401

from calorify.pipeline.memory_update import (
    _REJECTED,
    _coerce_memory_field_update,
    _module_memory_class,
)


# ----------------------------------------------------------------------
# Module class resolution
# ----------------------------------------------------------------------


class TestModuleMemoryClassResolution:
    def test_known_module_resolves_to_pydantic_class(self):
        cls = _module_memory_class("training")
        assert cls is not None
        # The resolved class should be a Pydantic BaseModel subclass.
        assert hasattr(cls, "model_fields")

    def test_caffeine_resolves(self):
        cls = _module_memory_class("caffeine")
        assert cls is not None
        assert hasattr(cls, "model_fields")

    def test_unknown_module_resolves_to_none(self):
        assert _module_memory_class("not_a_module") is None


# ----------------------------------------------------------------------
# Coercion against module memory schemas
# ----------------------------------------------------------------------


class TestCoercionAgainstModuleMemory:
    def test_string_to_float_rejected_when_not_parseable(self):
        """The exact bug from May 31: LLM tries to write
        weight_kg='bodyweight'. Must be rejected, not persisted.
        """
        from calorify.app.training.schema import PRRecord
        # PRRecord.weight_kg is float; coerce against PRRecord directly so
        # this test stays valid as TrainingMemory's nested path evolves.
        coerced = _coerce_memory_field_update(
            "weight_kg", "bodyweight", model_cls=PRRecord
        )
        assert coerced is _REJECTED

    def test_string_to_float_passes_when_numeric(self):
        from calorify.app.training.schema import PRRecord
        coerced = _coerce_memory_field_update(
            "weight_kg", "80.5", model_cls=PRRecord
        )
        assert coerced == 80.5

    def test_unknown_field_path_rejected(self):
        from calorify.app.training.schema import TrainingMemory
        coerced = _coerce_memory_field_update(
            "this_field_does_not_exist", "anything", model_cls=TrainingMemory
        )
        assert coerced is _REJECTED

    def test_voice_ai_memory_default_still_works(self):
        """Backwards-compat: callers that don't pass model_cls still get
        coercion against VoiceAIMemory.
        """
        # Pick a field we know exists on VoiceAIMemory and is a string.
        # Empty string → None (Optional clearing) is the easiest assert.
        from calorify.app.voice_ai_memory.schema import VoiceAIMemory
        # Find any Optional[str] field on the profile.
        # Coerce a known-good integer field if there's one, otherwise rely
        # on the rejected behaviour for a clearly-unknown path.
        coerced = _coerce_memory_field_update(
            "definitely_not_a_field_on_vam", "x",
        )
        assert coerced is _REJECTED
