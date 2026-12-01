"""
BaseModuleMemory — the common Pydantic model that every module memory
document inherits from.

Module memories store baselines, templates, and free-form notes that the
AI pipeline and post-processing steps read and update.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from typing_extensions import Self

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from calorify.core.enums import ModuleName

logger = logging.getLogger(__name__)


# Cap on how many "drop bad path + retry" rounds we'll attempt before
# giving up and falling back to a minimal-defaults instance. Each round
# drops every leaf flagged by Pydantic, so two rounds is normally enough.
_FROM_MONGO_MAX_RECOVERY_ROUNDS = 4


def _drop_leaf_at_path(data: Any, path: tuple) -> bool:
    """Remove the leaf value addressed by ``path`` from a nested structure.

    Walks the path through dicts and lists. Returns True if a leaf was
    removed. Used by ``from_mongo`` to drop fields that Pydantic could not
    validate so the surrounding document can still load.
    """
    if not path:
        return False
    if len(path) == 1:
        key = path[0]
        if isinstance(data, dict) and key in data:
            data.pop(key)
            return True
        if isinstance(data, list) and isinstance(key, int) and 0 <= key < len(data):
            data.pop(key)
            return True
        return False
    head, rest = path[0], path[1:]
    if isinstance(data, dict) and head in data:
        return _drop_leaf_at_path(data[head], rest)
    if isinstance(data, list) and isinstance(head, int) and 0 <= head < len(data):
        return _drop_leaf_at_path(data[head], rest)
    return False


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MemoryUpdatedBy(str, Enum):
    """Who last updated the memory document."""

    CONVERSATION = "conversation"
    NIGHTLY_JOB = "nightly_job"
    SYSTEM = "system"


class MemoryMetadata(BaseModel):
    """Nested metadata block matching the architecture spec."""

    created_at: datetime = Field(default_factory=_utcnow)
    last_updated: datetime = Field(default_factory=_utcnow)
    last_updated_by: MemoryUpdatedBy = MemoryUpdatedBy.SYSTEM


class BaseModuleMemory(BaseModel):
    """Base schema shared by every module memory document."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    module: ModuleName
    baselines: dict[str, Any] = Field(default_factory=dict)
    templates: dict[str, Any] = Field(default_factory=dict)
    memory_notes: str = ""
    metadata: MemoryMetadata = Field(default_factory=MemoryMetadata)

    # ------------------------------------------------------------------
    # MongoDB serialisation helpers
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict.

        Same conventions as ``BaseEvent.to_mongo()``.
        """
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        data["module"] = self.module.value

        # Flatten metadata enum
        if "metadata" in data and "last_updated_by" in data["metadata"]:
            val = data["metadata"]["last_updated_by"]
            if hasattr(val, "value"):
                data["metadata"]["last_updated_by"] = val.value

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct a model instance from a raw MongoDB document.

        Partial-recovery mode: if strict ``model_validate`` fails (a writer
        produced a value the schema doesn't accept), drop only the
        unparseable leaves and re-validate. The surrounding document
        survives, the bad fields fall back to their declared defaults, and
        every dropped path is logged so the writer can be traced. Only
        falls back to a minimal-defaults skeleton if even partial recovery
        cannot produce a valid document.
        """
        if doc is None:
            raise ValueError("Cannot construct memory from None document")

        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])

        first_exc: Optional[ValidationError] = None
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            first_exc = exc

        # Iteratively drop bad leaves and retry. Pydantic surfaces every
        # invalid path in one error object, but applying one round of
        # drops can reveal new errors on the parent path (e.g. dropping a
        # missing required sub-field makes the parent dict valid again).
        dropped_paths: list[tuple[tuple, str]] = []
        last_exc: ValidationError = first_exc
        cleaned: Any = data

        for _round in range(_FROM_MONGO_MAX_RECOVERY_ROUNDS):
            paths_this_round: list[tuple[tuple, str, str]] = []
            for err in last_exc.errors():
                loc = err.get("loc") or ()
                msg = err.get("msg") or ""
                err_type = err.get("type") or ""
                if not loc:
                    continue
                paths_this_round.append((tuple(loc), msg, err_type))

            if not paths_this_round:
                break

            any_dropped = False
            for path, msg, err_type in paths_this_round:
                # For "missing required field" errors, dropping the leaf is
                # a no-op (the field already isn't there). The right move
                # is to drop the parent — the whole sub-object is
                # un-constructable. This is what lets us recover from e.g.
                # a single corrupt PRRecord without losing every PR.
                target_path = path
                if "missing" in err_type and len(path) > 1:
                    target_path = path[:-1]
                if _drop_leaf_at_path(cleaned, target_path):
                    dropped_paths.append((target_path, msg))
                    any_dropped = True

            if not any_dropped:
                break

            try:
                instance = cls.model_validate(cleaned)
                logger.warning(
                    "[BASE-MEMORY] %s.from_mongo: recovered after dropping %d "
                    "bad field(s) (user_id=%s): %s",
                    cls.__name__,
                    len(dropped_paths),
                    data.get("user_id", "?"),
                    "; ".join(
                        f"{'.'.join(str(p) for p in path)}={msg[:60]}"
                        for path, msg in dropped_paths[:8]
                    ),
                )
                return instance
            except ValidationError as exc:
                last_exc = exc

        # Final fallback — return a minimal default instance keyed on
        # user_id (and module if present). Better than raising and losing
        # the whole memory because of a few bad fields.
        logger.error(
            "[BASE-MEMORY] %s.from_mongo: partial recovery exhausted after %d "
            "round(s); falling back to defaults. user_id=%s, last_errors=%d, "
            "dropped_so_far=%d",
            cls.__name__,
            _FROM_MONGO_MAX_RECOVERY_ROUNDS,
            data.get("user_id", "?"),
            len(last_exc.errors()),
            len(dropped_paths),
        )
        minimal: dict[str, Any] = {}
        if data.get("user_id"):
            minimal["user_id"] = data["user_id"]
        if data.get("module"):
            minimal["module"] = data["module"]
        try:
            return cls.model_validate(minimal)
        except ValidationError:
            # If even the skeleton won't validate (e.g. required field with
            # no default), re-raise the original error so the caller sees
            # the real problem instead of a misleading one.
            assert first_exc is not None
            raise first_exc
