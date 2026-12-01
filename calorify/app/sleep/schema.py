"""
Sleep module schemas — event, memory, and supporting models.

Collection: ``SleepEvent``   Module: ``sleep``
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class Restfulness(str, Enum):
    """How rested the user felt after waking."""

    VERY_RESTED = "very_rested"
    RESTED = "rested"
    OKAY = "okay"
    TIRED = "tired"
    EXHAUSTED = "exhausted"


class DeepSleepQuality(str, Enum):
    """Perceived quality of deep sleep."""

    GOOD = "good"
    AVERAGE = "average"
    POOR = "poor"


class DisruptionType(str, Enum):
    """Types of sleep disruptions."""

    WOKE_UP = "woke_up"
    BATHROOM = "bathroom"
    NOISE = "noise"
    TEMPERATURE = "temperature"
    PAIN = "pain"
    ANXIETY = "anxiety"
    PARTNER = "partner"
    PET = "pet"
    CHILD = "child"
    OTHER = "other"


class RoomTemperature(str, Enum):
    """Perceived room temperature during sleep."""

    TOO_COLD = "too_cold"
    COMFORTABLE = "comfortable"
    TOO_HOT = "too_hot"


class Darkness(str, Enum):
    """Room darkness level."""

    VERY_DARK = "very_dark"
    SOMEWHAT_DARK = "somewhat_dark"
    TOO_BRIGHT = "too_bright"


class NoiseLevel(str, Enum):
    """Ambient noise level."""

    SILENT = "silent"
    QUIET = "quiet"
    SOME_NOISE = "some_noise"
    NOISY = "noisy"


class BedComfort(str, Enum):
    """Bed comfort level."""

    COMFORTABLE = "comfortable"
    OKAY = "okay"
    UNCOMFORTABLE = "uncomfortable"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class SleepDisruption(BaseModel):
    """A single disruption during a sleep session."""

    type: DisruptionType
    time: Optional[str] = None
    duration_minutes: Optional[int] = None
    notes: Optional[str] = None


class SleepEnvironment(BaseModel):
    """Environmental conditions during sleep."""

    room_temperature: Optional[RoomTemperature] = None
    darkness: Optional[Darkness] = None
    noise_level: Optional[NoiseLevel] = None
    bed_comfort: Optional[BedComfort] = None
    screen_before_bed: Optional[bool] = None
    screen_minutes_before_bed: Optional[int] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class SleepEvent(BaseEvent):
    """Sleep-specific event stored in the ``SleepEvent`` collection."""

    module: ModuleName = ModuleName.SLEEP

    # Core sleep fields
    bedtime: Optional[str] = None
    wake_time: Optional[str] = None
    duration_hours: Optional[float] = None
    time_to_fall_asleep_minutes: Optional[int] = None

    # Quality (1-10 integer scale, NOT an enum)
    sleep_quality: Optional[int] = Field(default=None, ge=1, le=10)

    # Subjective feel
    restfulness: Optional[Restfulness] = None
    deep_sleep_quality: Optional[DeepSleepQuality] = None

    # Disruptions
    disruptions: List[SleepDisruption] = Field(default_factory=list)
    total_disruptions: Optional[int] = None

    # Environment
    environment: SleepEnvironment = Field(default_factory=SleepEnvironment)

    # Nap flag
    nap: Optional[bool] = None

    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        if self.restfulness is not None:
            data["restfulness"] = self.restfulness.value
        if self.deep_sleep_quality is not None:
            data["deep_sleep_quality"] = self.deep_sleep_quality.value

        # Serialize disruption enums
        if data.get("disruptions"):
            for disruption in data["disruptions"]:
                if "type" in disruption and hasattr(disruption["type"], "value"):
                    disruption["type"] = disruption["type"].value

        # Serialize environment enums
        env = data.get("environment", {})
        for env_field in ("room_temperature", "darkness", "noise_level", "bed_comfort"):
            if env_field in env and hasattr(env[env_field], "value"):
                env[env_field] = env[env_field].value

        return data


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class SleepBaselines(BaseModel):
    """Computed baseline metrics for a user's sleep history."""

    bedtime_usual: Optional[str] = None
    duration_usual: Optional[float] = None
    naps_frequently: Optional[bool] = None
    typical_nap_time: Optional[str] = None
    typical_nap_duration: Optional[float] = None
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory — templates
# ---------------------------------------------------------------------------


class TemplateStatus(str, Enum):
    """Lifecycle status of a sleep template."""

    ESTABLISHED = "established"
    EMERGING = "emerging"
    FADING = "fading"


class BedtimeRoutineTemplate(BaseModel):
    """A recurring bedtime routine template."""

    activities: List[str] = Field(default_factory=list)
    typical_start_time: Optional[str] = None
    last_done: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[TemplateStatus] = None


class SleepTemplates(BaseModel):
    """Recurring templates for a user's sleep patterns."""

    usual_bedtime_routine: BedtimeRoutineTemplate = Field(default_factory=BedtimeRoutineTemplate)


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class SleepEventLLMResponse(BaseModel):
    """LLM extraction schema for sleep events."""

    event_date: datetime
    bedtime: Optional[str] = None
    wake_time: Optional[str] = None
    duration_hours: Optional[float] = None
    time_to_fall_asleep_minutes: Optional[int] = None
    sleep_quality: Optional[int] = None
    restfulness: Optional[Restfulness] = None
    deep_sleep_quality: Optional[DeepSleepQuality] = None
    disruptions: List[SleepDisruption] = Field(default_factory=list)
    total_disruptions: Optional[int] = None
    environment: SleepEnvironment = Field(default_factory=SleepEnvironment)
    nap: Optional[bool] = None
    notes: Optional[str] = None


class SleepMemory(BaseModuleMemory):
    """Persistent memory document for the sleep module."""

    module: ModuleName = ModuleName.SLEEP
    baselines: SleepBaselines = Field(default_factory=SleepBaselines)
    templates: SleepTemplates = Field(default_factory=SleepTemplates)
