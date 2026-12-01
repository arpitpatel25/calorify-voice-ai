"""Daily protein tracking — one document per user per day.

Collection: ``DailyProteinTracking``
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from pydantic import BaseModel, Field


class MealProteinEntry(BaseModel):
    """Protein contribution from a single meal event."""

    event_id: str
    protein_g: float
    added_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DailyProteinTracking(BaseModel):
    """Daily protein total for a user."""

    id: Optional[str] = Field(None, alias="_id")
    user_id: str
    date: str  # YYYY-MM-DD
    total_protein_g: float = 0.0
    target_protein_g: Optional[float] = None
    target_met: bool = False
    meal_entries: List[MealProteinEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
