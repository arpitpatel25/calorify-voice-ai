"""Tests for the responder fact-pack projection (Tier 4 of the audit).

Covers:
* The builder projects module memory + events into the typed pack
  without losing information or raising on missing inputs.
* The renderer produces a compact, useful prompt section.
* Integration: building from a real-shaped module-memories dict and
  rendering through the prompt builder Layer 5 path produces a sane
  prompt fragment.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import calorify.app._module_imports  # noqa: F401 — register modules

from calorify.app.caffeine.schema import (
    CaffeineHabit,
    CaffeineMemory,
    CaffeineTemplates,
    CaffeineTemplateStatus,
)
from calorify.app.training.schema import (
    PRRecord,
    StreakSnapshot,
    TrainingBaselines,
    TrainingMemory,
)
from calorify.core.enums import ModuleName
from calorify.voice.module_fact_pack import (
    ModuleFactPack,
    build_module_fact_pack,
    render_fact_pack_for_prompt,
)


# ----------------------------------------------------------------------
# Builder — empty input
# ----------------------------------------------------------------------


class TestBuilderEmptyInputs:
    def test_no_memories_no_events_returns_empty_pack(self):
        pack = build_module_fact_pack({}, {})
        assert pack.is_empty()

    def test_unknown_module_keys_are_ignored(self):
        pack = build_module_fact_pack({"weather_module": object()}, {})
        assert pack.is_empty()


# ----------------------------------------------------------------------
# Builder — training projection
# ----------------------------------------------------------------------


class TestTrainingProjection:
    def _memory(self, **kw) -> TrainingMemory:
        prs = kw.pop("pr_records", {})
        streak = kw.pop("streak", StreakSnapshot())
        baselines = kw.pop("baselines", TrainingBaselines())
        return TrainingMemory(
            user_id="u1",
            pr_records=prs,
            streak=streak,
            baselines=baselines,
        )

    def _pr(self, name: str, weight: float, reps: int, vol: float) -> PRRecord:
        return PRRecord(
            exercise_name=name,
            weight_kg=weight,
            reps=reps,
            volume=vol,
            achieved_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )

    def test_top_prs_are_volume_ranked(self):
        memory = self._memory(
            pr_records={
                "bench": self._pr("Bench Press", 80.0, 8, 640.0),
                "squat": self._pr("Squat", 100.0, 5, 500.0),
                "deadlift": self._pr("Deadlift", 120.0, 5, 600.0),
            },
        )
        pack = build_module_fact_pack({ModuleName.TRAINING: memory}, {})
        assert pack.training is not None
        names = [pr.exercise_name for pr in pack.training.top_prs]
        assert names == ["Bench Press", "Deadlift", "Squat"]

    def test_streak_and_baselines_propagate(self):
        memory = self._memory(
            streak=StreakSnapshot(
                current_streak=7,
                last_session_date=datetime(2026, 5, 30, tzinfo=timezone.utc),
            ),
            baselines=TrainingBaselines(weekly_volume_avg_kg=4250.5),
        )
        pack = build_module_fact_pack({ModuleName.TRAINING: memory}, {})
        assert pack.training is not None
        assert pack.training.current_streak == 7
        assert pack.training.last_session_date == "2026-05-30"
        assert pack.training.weekly_volume_avg_kg == 4250.5

    def test_recent_sessions_from_events(self):
        events = [
            {
                "event_date": datetime(2026, 5, 28, tzinfo=timezone.utc),
                "training_type": "strength",
                "strength_data": {
                    "exercises": [
                        {
                            "exercise_name": "Bench Press",
                            "sets": [
                                {"weight_kg": 80, "reps": 8},
                                {"weight_kg": 80, "reps": 6},
                            ],
                        },
                    ],
                },
            },
        ]
        pack = build_module_fact_pack({}, {"TrainingEvent": events})
        assert pack.training is not None
        assert len(pack.training.recent_sessions) == 1
        assert pack.training.recent_sessions[0].date == "2026-05-28"
        assert "Bench Press" in pack.training.recent_sessions[0].summary
        assert "80" in pack.training.recent_sessions[0].summary


# ----------------------------------------------------------------------
# Builder — caffeine projection
# ----------------------------------------------------------------------


class TestCaffeineProjection:
    def test_active_templates_only_lapsed_dropped(self):
        memory = CaffeineMemory(
            user_id="u1",
            templates=CaffeineTemplates(
                morning_caffeine=[
                    CaffeineHabit(
                        source="coffee",
                        usual_time="08:00",
                        status=CaffeineTemplateStatus.ACTIVE,
                    ),
                ],
                afternoon_caffeine=[],
                evening_caffeine=[
                    CaffeineHabit(
                        source="tea",
                        usual_time="20:00",
                        status=CaffeineTemplateStatus.LAPSED,
                    ),
                ],
            ),
        )
        pack = build_module_fact_pack({ModuleName.CAFFEINE: memory}, {})
        assert pack.caffeine is not None
        sources = [t.source for t in pack.caffeine.active_templates]
        assert "coffee" in sources
        assert "tea" not in sources  # lapsed dropped

    def test_week_intake_count(self):
        events = [{"event_date": datetime(2026, 6, 1)} for _ in range(5)]
        pack = build_module_fact_pack({}, {"CaffeineEvent": events})
        assert pack.caffeine is not None
        assert pack.caffeine.week_intake_count == 5


# ----------------------------------------------------------------------
# Renderer — produces useful prompt section
# ----------------------------------------------------------------------


class TestRendering:
    def test_empty_pack_renders_empty(self):
        assert render_fact_pack_for_prompt(None) == ""
        assert render_fact_pack_for_prompt(ModuleFactPack()) == ""

    def test_training_section_includes_prs_and_streak(self):
        from calorify.voice.module_fact_pack import (
            TrainingFactPack,
            TrainingPRFact,
        )
        pack = ModuleFactPack(
            training=TrainingFactPack(
                top_prs=[
                    TrainingPRFact(
                        exercise_name="Bench Press",
                        weight_kg=80.0,
                        reps=8,
                        achieved_at="2026-05-01",
                    ),
                ],
                current_streak=7,
                last_session_date="2026-05-30",
            ),
        )
        out = render_fact_pack_for_prompt(pack)
        assert "USER FACTS" in out
        assert "Bench Press" in out
        assert "80" in out
        assert "streak 7" in out

    def test_caffeine_section_lists_active_templates(self):
        from calorify.voice.module_fact_pack import (
            CaffeineFactPack,
            CaffeineTemplateFact,
        )
        pack = ModuleFactPack(
            caffeine=CaffeineFactPack(
                active_templates=[
                    CaffeineTemplateFact(
                        source="coffee", usual_time="08:00", status="active"
                    ),
                ],
                week_intake_count=4,
            ),
        )
        out = render_fact_pack_for_prompt(pack)
        assert "Caffeine" in out
        assert "coffee" in out
        assert "08:00" in out
        assert "4 drinks" in out


# ----------------------------------------------------------------------
# Integration — prompt builder uses the pack
# ----------------------------------------------------------------------


class TestPromptBuilderIntegration:
    def test_user_context_with_pack_appears_in_system_prompt(self):
        from calorify.app.conversation.schema import ConversationMode
        from calorify.voice.module_fact_pack import (
            ModuleFactPack,
            TrainingFactPack,
            TrainingPRFact,
        )
        from calorify.voice.prompt_builder import UserContext, build_system_prompt

        pack = ModuleFactPack(
            training=TrainingFactPack(
                top_prs=[
                    TrainingPRFact(
                        exercise_name="Bench Press",
                        weight_kg=80.0,
                        reps=8,
                    ),
                ],
                current_streak=5,
            ),
        )
        ctx = UserContext(name="Arpit", module_facts=pack)
        prompt = build_system_prompt(
            mode=ConversationMode.STANDARD,
            user_context=ctx,
        )
        assert "USER FACTS" in prompt
        assert "Bench Press" in prompt

    def test_user_context_without_pack_omits_section(self):
        from calorify.app.conversation.schema import ConversationMode
        from calorify.voice.prompt_builder import UserContext, build_system_prompt

        ctx = UserContext(name="Arpit", module_facts=None)
        prompt = build_system_prompt(
            mode=ConversationMode.STANDARD,
            user_context=ctx,
        )
        assert "USER FACTS" not in prompt
