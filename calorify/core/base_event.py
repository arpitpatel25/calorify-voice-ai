"""
BaseEvent — the common Pydantic model that every module event inherits from.

Handles MongoDB ObjectId <-> str conversion and enum <-> string serialisation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from typing_extensions import Self

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field

from calorify.core.enums import EventSource, ModuleName


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BaseEvent(BaseModel):
    """Base schema shared by every module event document."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    module: ModuleName
    event_date: datetime
    timestamp: datetime = Field(default_factory=_utcnow)
    logged_via: EventSource = EventSource.MANUAL
    conversation_id: Optional[str] = None
    deleted: bool = False
    processed: bool = False
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # MongoDB serialisation helpers
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict.

        - ``id`` is mapped to ``_id`` as an ``ObjectId`` (omitted when None
          so MongoDB auto-generates it).
        - Enum fields are stored as their string values.
        """
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        # Enums -> raw strings for storage
        data["module"] = self.module.value
        data["logged_via"] = self.logged_via.value

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct a model instance from a raw MongoDB document.

        - ``_id`` (ObjectId) is converted to a plain string.
        - String fields are lifted back into their enum counterparts by
          Pydantic validation.
        """
        if doc is None:
            raise ValueError("Cannot construct event from None document")

        data = dict(doc)

        # ObjectId -> str
        if "_id" in data:
            data["_id"] = str(data["_id"])

        return cls.model_validate(data)
