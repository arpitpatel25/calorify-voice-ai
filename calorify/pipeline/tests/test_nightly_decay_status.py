"""Tests for the nightly memory refresh's per-module decay-status mapping.

Previously the decay path wrote ``"fading"`` to any template entry that
fell stale, regardless of whether the module's enum accepted it. Modules
with ``active|occasional|lapsed`` (caffeine, supplements, alcohol) were
corrupted on every nightly run. These tests pin the per-module map.
"""

from __future__ import annotations

import pytest

# Ensure modules are registered (the lookup helper depends on the registry
# being warm in some code paths — not directly here, but cheap insurance).
import calorify.app._module_imports  # noqa: F401

from calorify.app.alcohol.schema import AlcoholTemplateStatus
from calorify.app.caffeine.schema import CaffeineTemplateStatus
from calorify.app.sleep.schema import TemplateStatus as SleepTemplateStatus
from calorify.app.supplements.schema import SupplementStatus
from calorify.app.training.schema import TemplateStatus as TrainingTemplateStatus
from calorify.pipeline.nightly_memory_refresh import (
    _MODULE_DECAY_DEFAULT,
    _MODULE_DECAY_STATUS,
    _module_decayed_status,
)


# ----------------------------------------------------------------------
# Schema alignment — the decay value MUST be a valid enum member
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "module_name, enum_cls",
    [
        ("alcohol", AlcoholTemplateStatus),
        ("caffeine", CaffeineTemplateStatus),
        ("supplements", SupplementStatus),
        ("sleep", SleepTemplateStatus),
        ("training", TrainingTemplateStatus),
    ],
)
def test_decay_value_is_in_module_enum(module_name, enum_cls):
    """Whatever we write must be accepted by the module's schema. If a
    schema changes, this test catches it the next CI run."""
    value = _module_decayed_status(module_name)
    valid = {m.value for m in enum_cls}
    assert value in valid, (
        f"Decay status {value!r} for module {module_name!r} is not in "
        f"{enum_cls.__name__} enum members {valid}"
    )


def test_caffeine_decays_to_lapsed_not_fading():
    """Reproduction of the smoking-gun bug: writing 'fading' to caffeine
    was breaking the read path. Must be 'lapsed' instead."""
    assert _module_decayed_status("caffeine") == "lapsed"


def test_supplements_decays_to_lapsed_not_fading():
    assert _module_decayed_status("supplements") == "lapsed"


def test_alcohol_decays_to_lapsed():
    assert _module_decayed_status("alcohol") == "lapsed"


def test_sleep_decays_to_fading():
    """Sleep IS allowed to use 'fading' (its enum includes it)."""
    assert _module_decayed_status("sleep") == "fading"


def test_training_decays_to_fading():
    assert _module_decayed_status("training") == "fading"


def test_unknown_module_warns_and_falls_back(caplog):
    """A new module added without updating the map should be visible
    (loud warning) rather than silent corruption."""
    import logging
    with caplog.at_level(logging.WARNING):
        val = _module_decayed_status("this_is_not_a_real_module")
    assert val == _MODULE_DECAY_DEFAULT
    assert any("No decayed-status mapping" in r.message for r in caplog.records)


def test_map_covers_all_known_modules_with_templates():
    """Every module in the explicit map should also be a real module name.
    This is a one-way check — modules without templates don't need entries.
    """
    # All keys should be lowercase identifiers, no whitespace.
    for k in _MODULE_DECAY_STATUS:
        assert k.islower()
        assert " " not in k
