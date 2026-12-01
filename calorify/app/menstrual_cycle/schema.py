"""
Menstrual Cycle module schemas — event, memory, and supporting models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName


class CycleEventType(str, Enum):
    """Recognised menstrual cycle event types."""

    PERIOD_START = "period_start"
    PERIOD_END = "period_end"
    SYMPTOM_LOG = "symptom_log"
    DAILY_LOG = "daily_log"


class FlowIntensity(str, Enum):
    """Recognised menstrual flow intensity levels."""

    LIGHT = "light"
    MEDIUM = "medium"
    HEAVY = "heavy"
    SPOTTING = "spotting"


class CycleSymptomName(str, Enum):
    """Recognised menstrual cycle symptoms."""

    CRAMPS = "cramps"
    BLOATING = "bloating"
    HEADACHE = "headache"
    FATIGUE = "fatigue"
    MOOD_SWINGS = "mood_swings"
    BREAST_TENDERNESS = "breast_tenderness"
    ACNE = "acne"
    CRAVINGS = "cravings"
    NAUSEA = "nausea"
    BACK_PAIN = "back_pain"
    INSOMNIA = "insomnia"


class TrainingImpact(str, Enum):
    """How the cycle impacts training."""

    NO_IMPACT = "no_impact"
    REDUCED_INTENSITY = "reduced_intensity"
    MODIFIED_WORKOUT = "modified_workout"
    SKIPPED = "skipped"


class CyclePhase(str, Enum):
    """Recognised menstrual cycle phases."""

    MENSTRUAL = "menstrual"
    FOLLICULAR = "follicular"
    OVULATION = "ovulation"
    LUTEAL = "luteal"


class CycleRegularity(str, Enum):
    """Recognised cycle regularity categories."""

    REGULAR = "regular"
    SOMEWHAT_REGULAR = "somewhat_regular"
    IRREGULAR = "irregular"


class CycleSymptom(BaseModel):
    """A single symptom entry with severity."""

    symptom: CycleSymptomName
    severity: int = Field(ge=1, le=10)


# ---------------------------------------------------------------------------
# Baseline sub-models
# ---------------------------------------------------------------------------


class PhaseSymptomBaseline(BaseModel):
    """Average symptom severity for a specific symptom in a specific phase."""

    symptom: CycleSymptomName
    avg_severity: float = Field(ge=0, le=10)
    occurrence_rate: Optional[float] = None  # 0.0-1.0, how often this symptom appears


class MenstrualCycleEventLLMResponse(BaseModel):
    """LLM extraction schema for menstrual cycle events."""

    event_date: datetime
    event_type: Optional[CycleEventType] = None
    cycle_phase: Optional[CyclePhase] = None
    flow_intensity: Optional[FlowIntensity] = None
    symptoms: list[CycleSymptom] = Field(default_factory=list)
    energy_level: Optional[int] = Field(default=None, ge=1, le=10)
    mood: Optional[str] = None
    training_impact: Optional[TrainingImpact] = None
    notes: Optional[str] = None


class MenstrualCycleEvent(BaseEvent):
    """Menstrual-cycle-specific event stored in the ``MenstrualCycleEvent`` collection."""

    module: ModuleName = ModuleName.MENSTRUAL_CYCLE
    event_type: Optional[CycleEventType] = None
    cycle_id: Optional[str] = None
    cycle_phase: Optional[CyclePhase] = None
    flow_intensity: Optional[FlowIntensity] = None
    symptoms: list[CycleSymptom] = Field(default_factory=list)
    energy_level: Optional[int] = Field(default=None, ge=1, le=10)
    mood: Optional[str] = None
    training_impact: Optional[TrainingImpact] = None
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        if self.event_type is not None:
            data["event_type"] = self.event_type.value
        if self.flow_intensity is not None:
            data["flow_intensity"] = self.flow_intensity.value
        if self.cycle_phase is not None:
            data["cycle_phase"] = self.cycle_phase.value
        if self.training_impact is not None:
            data["training_impact"] = self.training_impact.value
        data["symptoms"] = [
            {"symptom": s.symptom.value, "severity": s.severity} for s in self.symptoms
        ]
        return data


class MenstrualCycleBaselines(BaseModel):
    """Computed baseline metrics for a user's menstrual cycle history."""

    average_cycle_length: Optional[int] = None
    average_period_duration: Optional[int] = None
    cycle_regularity: Optional[CycleRegularity] = None
    typical_cycle_start_day: Optional[int] = None
    typical_symptoms_by_phase: dict[str, list[PhaseSymptomBaseline]] = Field(
        default_factory=dict
    )
    typical_energy_by_phase: dict[str, float] = Field(default_factory=dict)
    typical_training_impact_by_phase: dict[str, str] = Field(default_factory=dict)
    last_calculated: Optional[datetime] = None


class CurrentCycle(BaseModel):
    """Tracks the user's current menstrual cycle state."""

    cycle_id: Optional[str] = None
    cycle_number: Optional[int] = None
    started: Optional[datetime] = None
    estimated_end: Optional[datetime] = None
    current_phase: Optional[CyclePhase] = None
    current_day: Optional[int] = None
    next_period_predicted: Optional[datetime] = None


class MenstrualCycleMemory(BaseModuleMemory):
    """Persistent memory document for the menstrual cycle module."""

    module: ModuleName = ModuleName.MENSTRUAL_CYCLE
    baselines: MenstrualCycleBaselines = Field(default_factory=MenstrualCycleBaselines)
    current_cycle: CurrentCycle = Field(default_factory=CurrentCycle)
