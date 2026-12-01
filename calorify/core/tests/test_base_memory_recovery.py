"""Tests for ``BaseModuleMemory.from_mongo`` partial-recovery mode.

The audit identified that strict ``model_validate`` was nuking entire
memory documents when a single field had bad data (writer bugs caused
``status='fading'`` on enums that don't allow it, ``weight_kg='bodyweight'``
on numeric fields, etc.). These tests pin down the new behaviour:

* A document that strict-validates returns unchanged.
* A document with one bad leaf returns with that leaf defaulted.
* A document with multiple bad leaves across nested structures recovers.
* A document so corrupt nothing parses falls back to a minimal-defaults
  instance keyed on ``user_id`` + ``module``.
"""

from __future__ import annotations

import pytest

from calorify.app.caffeine.schema import CaffeineMemory
from calorify.app.training.schema import TrainingMemory
from calorify.core.base_memory import _drop_leaf_at_path
from calorify.core.enums import ModuleName


# ----------------------------------------------------------------------
# _drop_leaf_at_path — the helper under from_mongo
# ----------------------------------------------------------------------


class TestDropLeafAtPath:
    def test_drops_top_level_key(self):
        data = {"a": 1, "b": 2}
        assert _drop_leaf_at_path(data, ("a",)) is True
        assert data == {"b": 2}

    def test_drops_nested_dict_key(self):
        data = {"a": {"b": {"c": 1}}}
        assert _drop_leaf_at_path(data, ("a", "b", "c")) is True
        assert data == {"a": {"b": {}}}

    def test_drops_list_element_by_index(self):
        data = {"items": ["x", "y", "z"]}
        assert _drop_leaf_at_path(data, ("items", 1)) is True
        assert data == {"items": ["x", "z"]}

    def test_drops_field_inside_list_element(self):
        data = {"items": [{"k": 1, "v": "bad"}, {"k": 2, "v": "ok"}]}
        assert _drop_leaf_at_path(data, ("items", 0, "v")) is True
        assert data == {"items": [{"k": 1}, {"k": 2, "v": "ok"}]}

    def test_missing_path_returns_false(self):
        data = {"a": 1}
        assert _drop_leaf_at_path(data, ("z",)) is False
        assert data == {"a": 1}

    def test_empty_path_returns_false(self):
        data = {"a": 1}
        assert _drop_leaf_at_path(data, ()) is False


# ----------------------------------------------------------------------
# CaffeineMemory — the smoking-gun module
# ----------------------------------------------------------------------


class TestCaffeineMemoryRecovery:
    def test_clean_document_loads(self):
        doc = {
            "user_id": "u1",
            "module": "caffeine",
            "templates": {
                "morning_caffeine": [
                    {
                        "source": "coffee",
                        "usual_time": "08:00",
                        "frequency_14d": 5,
                        "status": "active",
                    }
                ],
                "afternoon_caffeine": [],
                "evening_caffeine": [],
            },
        }
        mem = CaffeineMemory.from_mongo(doc)
        assert mem.user_id == "u1"
        assert len(mem.templates.morning_caffeine) == 1
        assert mem.templates.morning_caffeine[0].status.value == "active"

    def test_invalid_status_field_is_dropped_not_whole_memory(self):
        """Reproduces the 2026-05-31 corruption: status='fading' on a
        memory whose enum only allows active/occasional/lapsed. Before
        the fix this raised ValidationError and the whole memory was
        dropped. Now the bad status is dropped and the rest survives.
        """
        doc = {
            "user_id": "u1",
            "module": "caffeine",
            "templates": {
                "morning_caffeine": [
                    {
                        "source": "coffee",
                        "usual_time": "08:00",
                        "frequency_14d": 5,
                        "status": "fading",  # ← invalid, was breaking the whole load
                    }
                ],
                "afternoon_caffeine": [],
                "evening_caffeine": [],
            },
        }
        mem = CaffeineMemory.from_mongo(doc)
        assert mem.user_id == "u1"
        assert len(mem.templates.morning_caffeine) == 1
        # The bad status is gone — field is Optional so it defaults to None.
        assert mem.templates.morning_caffeine[0].status is None
        # Surrounding data is preserved.
        assert mem.templates.morning_caffeine[0].usual_time == "08:00"
        assert mem.templates.morning_caffeine[0].frequency_14d == 5

    def test_multiple_bad_statuses_recover_independently(self):
        doc = {
            "user_id": "u1",
            "module": "caffeine",
            "templates": {
                "morning_caffeine": [
                    {"source": "coffee", "status": "fading"},
                ],
                "evening_caffeine": [
                    {"source": "tea", "status": "established"},
                ],
                "afternoon_caffeine": [],
            },
        }
        mem = CaffeineMemory.from_mongo(doc)
        assert mem.templates.morning_caffeine[0].status is None
        assert mem.templates.evening_caffeine[0].status is None


# ----------------------------------------------------------------------
# TrainingMemory — the other smoking-gun module
# ----------------------------------------------------------------------


class TestTrainingMemoryRecovery:
    def _base_pr(self, **overrides):
        from datetime import datetime, timezone
        base = {
            "exercise_name": "Bench Press",
            "weight_kg": 80.0,
            "reps": 8,
            "volume": 640.0,
            "achieved_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
        }
        base.update(overrides)
        return base

    def test_clean_document_loads(self):
        doc = {
            "user_id": "u1",
            "module": "training",
            "pr_records": {
                "bench_press": self._base_pr(),
            },
        }
        mem = TrainingMemory.from_mongo(doc)
        assert "bench_press" in mem.pr_records
        assert mem.pr_records["bench_press"].weight_kg == 80.0

    def test_pr_with_string_weight_kg_is_dropped_not_whole_memory(self):
        """Reproduces ``weight_kg='bodyweight'`` from May 31 logs."""
        doc = {
            "user_id": "u1",
            "module": "training",
            "pr_records": {
                "pull_up": {
                    "exercise_name": "Pull-Up",
                    "weight_kg": "bodyweight",  # ← string in a float field
                    "reps": 10,
                },
                "bench_press": self._base_pr(),
            },
        }
        mem = TrainingMemory.from_mongo(doc)
        # The bench press record survives intact.
        assert "bench_press" in mem.pr_records
        # The pull-up record may have been dropped entirely or partially
        # depending on how Pydantic surfaces nested errors. The contract
        # is: the rest of the memory is usable.
        assert mem.user_id == "u1"

    def test_completely_corrupt_falls_back_to_minimal_defaults(self):
        """Even if the recovery rounds can't produce a fully-valid doc,
        the user gets back a minimal-defaults memory rather than nothing.
        """
        doc = {
            "user_id": "u1",
            "module": "training",
            "pr_records": "not even a dict",  # totally wrong shape
            "templates": "also not a dict",
            "streak": "garbage",
            "baselines": 42,
        }
        mem = TrainingMemory.from_mongo(doc)
        assert mem.user_id == "u1"
        assert mem.module == ModuleName.TRAINING
        # Everything else defaulted.
        assert mem.pr_records == {}

    def test_none_document_still_raises(self):
        # None is a programming error (no document found), not corruption.
        with pytest.raises(ValueError):
            TrainingMemory.from_mongo(None)
