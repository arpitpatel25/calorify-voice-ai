"""
Illness module schemas — event, memory, and supporting models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName


class IllnessType(str, Enum):
    """Recognised illness types."""

    COLD = "cold"
    FLU = "flu"
    STOMACH_BUG = "stomach_bug"
    COVID = "covid"
    ALLERGIES = "allergies"
    INFECTION = "infection"
    MIGRAINE = "migraine"
    OTHER = "other"


class IllnessStatus(str, Enum):
    """Recognised illness progression statuses."""

    ONSET = "onset"
    ACTIVE = "active"
    RECOVERING = "recovering"
    RESOLVED = "resolved"


class IllnessSymptomName(str, Enum):
    """Recognised illness symptoms."""

    FEVER = "fever"
    COUGH = "cough"
    SORE_THROAT = "sore_throat"
    CONGESTION = "congestion"
    BODY_ACHES = "body_aches"
    FATIGUE = "fatigue"
    NAUSEA = "nausea"
    VOMITING = "vomiting"
    DIARRHEA = "diarrhea"
    HEADACHE = "headache"


class IllnessTrainingImpact(str, Enum):
    """How illness impacts training."""

    NO_IMPACT = "no_impact"
    REDUCED = "reduced"
    SKIPPED = "skipped"
    BED_REST = "bed_rest"


class WorkImpact(str, Enum):
    """How illness impacts work."""

    WORKING_NORMAL = "working_normal"
    WORKING_REDUCED = "working_reduced"
    CALLED_OUT = "called_out"
    WFH = "wfh"


class AppetiteImpact(str, Enum):
    """How illness impacts appetite."""

    NORMAL = "normal"
    REDUCED = "reduced"
    NO_APPETITE = "no_appetite"
    INCREASED = "increased"


class IllnessFrequency(str, Enum):
    """Baseline illness frequency categories."""

    RARELY = "rarely"
    OCCASIONALLY = "occasionally"
    FREQUENTLY = "frequently"


class IllnessSymptom(BaseModel):
    """A single illness symptom entry with severity."""

    symptom: IllnessSymptomName
    severity: int = Field(ge=1, le=10)


class Medication(BaseModel):
    """A medication entry."""

    medication_name: str
    dosage: Optional[str] = None
    notes: Optional[str] = None


class IllnessEvent(BaseEvent):
    """Illness-specific event stored in the ``IllnessEvent`` collection."""

    module: ModuleName = ModuleName.ILLNESS
    illness_type: Optional[IllnessType] = None
    status: Optional[IllnessStatus] = None
    severity: Optional[int] = Field(default=None, ge=1, le=10)
    symptoms: list[IllnessSymptom] = Field(default_factory=list)
    temperature_f: Optional[float] = None
    temperature_c: Optional[float] = None
    training_impact: Optional[IllnessTrainingImpact] = None
    work_impact: Optional[WorkImpact] = None
    appetite_impact: Optional[AppetiteImpact] = None
    medications: list[Medication] = Field(default_factory=list)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        if self.illness_type is not None:
            data["illness_type"] = self.illness_type.value
        if self.status is not None:
            data["status"] = self.status.value
        if self.training_impact is not None:
            data["training_impact"] = self.training_impact.value
        if self.work_impact is not None:
            data["work_impact"] = self.work_impact.value
        if self.appetite_impact is not None:
            data["appetite_impact"] = self.appetite_impact.value
        data["symptoms"] = [
            {"symptom": s.symptom.value, "severity": s.severity} for s in self.symptoms
        ]
        data["medications"] = [m.model_dump() for m in self.medications]
        return data


class IllnessEventLLMResponse(BaseModel):
    """LLM extraction schema for illness events."""

    event_date: datetime
    illness_type: Optional[IllnessType] = None
    status: Optional[IllnessStatus] = None
    severity: Optional[int] = Field(default=None, ge=1, le=10)
    symptoms: list[IllnessSymptom] = Field(default_factory=list)
    temperature_f: Optional[float] = None
    temperature_c: Optional[float] = None
    training_impact: Optional[IllnessTrainingImpact] = None
    work_impact: Optional[WorkImpact] = None
    appetite_impact: Optional[AppetiteImpact] = None
    medications: list[Medication] = Field(default_factory=list)
    notes: Optional[str] = None


class IllnessBaselines(BaseModel):
    """Computed baseline metrics for a user's illness history."""

    illness_frequency: Optional[IllnessFrequency] = None
    typical_recovery_timeline: Optional[int] = None
    last_calculated: Optional[datetime] = None


class IllnessMemory(BaseModuleMemory):
    """Persistent memory document for the illness module."""

    module: ModuleName = ModuleName.ILLNESS
    baselines: IllnessBaselines = Field(default_factory=IllnessBaselines)
