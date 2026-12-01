"""
UserRepository — CRUD operations for the User collection.

One document per Firebase uid. Uses user_id (Firebase uid) as the
lookup key, NOT MongoDB _id.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.app.user.schema import User
from calorify.core.exceptions import DatabaseError, DuplicateError, NotFoundError

# Convenience alias: the fingerprint methods raise NotFoundError when the
# user or a specific fingerprint can't be found for an update. Keeping a
# distinct name in this file makes the intent obvious at call sites without
# growing the project-wide exception taxonomy.
NotFoundForUpdate = NotFoundError

# numpy is only needed on the EC2 voice-server path (speaker-ID embeddings).
# Lambda's HTTP API doesn't touch voice embeddings and shouldn't pay the
# ~30MB import cost. TYPE_CHECKING keeps annotations resolvable for
# IDEs/type-checkers without an actual runtime import.
if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)

COLLECTION_NAME = "User"


@dataclass(frozen=True)
class VoiceEmbeddingRecord:
    """Speaker-ID enrollment loaded from Mongo.

    ``embeddings`` is the source of truth — a list of one or more 192-dim
    L2-normalized vectors representing the user's voice across enrollment
    clips. Top-K verification scores `max(cos(query, e_i))`.

    ``embedding`` is a backwards-compat shim that returns either:
      - the first vector (when only legacy single-centroid storage exists), or
      - the mean of the top-K (when a top-K enrollment exists).
    Prefer ``embeddings`` in new code.
    """

    embeddings: list[np.ndarray]  # list of (192,) float32 L2-normalized
    threshold: float
    enrolled_at: datetime

    @property
    def embedding(self) -> np.ndarray:
        if not self.embeddings:
            raise ValueError("VoiceEmbeddingRecord has no embeddings")
        if len(self.embeddings) == 1:
            return self.embeddings[0]
        # Mean of top-K, L2-normalized — useful for code that still
        # expects a single centroid.
        import numpy as np  # lazy
        stacked = np.stack(self.embeddings, axis=0)
        mean = stacked.mean(axis=0)
        norm = np.linalg.norm(mean)
        if norm > 0:
            mean = mean / norm
        return mean.astype(np.float32)


class UserRepository:
    """Repository for the User collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    def create(self, user: User) -> str:
        """Insert a new User document. Returns the new document's string id."""
        existing = self.collection.find_one({"user_id": user.user_id})
        if existing:
            raise DuplicateError(entity="User", identifier=user.user_id)

        try:
            doc = user.to_mongo()
            result = self.collection.insert_one(doc)
            doc_id = str(result.inserted_id)
            logger.info("Created User for %s", user.user_id)
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to create User: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert into User collection",
                details={"error": str(exc)},
            ) from exc

    def get_by_user_id(self, user_id: str) -> Optional[User]:
        """Fetch User by Firebase uid. Returns None if not found."""
        try:
            doc = self.collection.find_one({"user_id": user_id})
        except PyMongoError as exc:
            logger.error("Failed to get User %s: %s", user_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from User collection",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return User.from_mongo(doc)

    def update(self, user_id: str, updates: dict) -> bool:
        """Apply partial updates to a User. Returns True if modified."""
        updates["updated_at"] = datetime.now(timezone.utc)
        try:
            result = self.collection.update_one(
                {"user_id": user_id},
                {"$set": updates},
            )
            if result.matched_count == 0:
                return False
            logger.info("Updated User %s", user_id)
            return True
        except PyMongoError as exc:
            logger.error("Failed to update User %s: %s", user_id, exc)
            raise DatabaseError(
                operation="update_one",
                message="Failed to update User",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def soft_delete(self, user_id: str) -> bool:
        """Soft-delete a User (set is_deleted=True, status=deleted)."""
        return self.update(user_id, {
            "is_deleted": True,
            "status": "deleted",
            "deleted_at": datetime.now(timezone.utc),
        })

    # ----- Per-device voice fingerprint storage -------------------------
    #
    # Multi-device support: a user has many fingerprints, one per audio
    # device (AirPods, gym buds, phone mic, …). The active fingerprint is
    # selected at session start by ``device_key`` sent from Flutter — slug
    # of the OS-reported product name (see PR notes). Falls back to
    # ``default_fingerprint_id`` when the device is unrecognised.
    #
    # The legacy single-fingerprint API (``set_voice_embedding(s)``,
    # ``get_voice_embedding``) is kept and now routes through the new
    # storage so existing callers (enrollment flow, session_factory)
    # continue to work without coordinated changes. The voice ws_server's
    # enrollment handler is updated separately to pass device_key.

    @staticmethod
    def _normalize_device_key(device_key: Optional[str]) -> Optional[str]:
        """Lowercase + strip + collapse whitespace to hyphens.

        Server-side defensive normalization. Flutter is expected to slug
        the OS productName the same way client-side, but normalising
        here too means a tiny client bug doesn't orphan fingerprints.
        Returns None for empty/whitespace input.
        """
        if not device_key:
            return None
        slug = "-".join(device_key.strip().lower().split())
        return slug or None

    def set_voice_embedding(
        self,
        user_id: str,
        embedding: "np.ndarray",
        threshold: float,
    ) -> None:
        """Persist a single-centroid voice embedding (legacy path).

        Routes through ``upsert_voice_fingerprint`` with the default
        device. Kept only for callers that haven't been updated to pass
        a device_key — once those go away this can be removed.
        """
        import numpy as np
        if embedding.shape != (192,):
            raise ValueError(f"Expected shape (192,), got {embedding.shape}")
        self.set_voice_embeddings(
            user_id, [embedding.astype(np.float32)], threshold,
        )

    def set_voice_embeddings(
        self,
        user_id: str,
        embeddings: "list[np.ndarray]",
        threshold: float,
    ) -> None:
        """Persist top-K voice embeddings (legacy path; no device info).

        Routes through ``upsert_voice_fingerprint`` writing into a
        single fingerprint with device_key="default", device_label="Default".
        Same back-compat purpose as ``set_voice_embedding`` above.
        """
        self.upsert_voice_fingerprint(
            user_id=user_id,
            device_key="default",
            device_label="Default",
            embeddings=embeddings,
            threshold=threshold,
        )

    def upsert_voice_fingerprint(
        self,
        user_id: str,
        *,
        device_key: str,
        device_label: str,
        embeddings: "list[np.ndarray]",
        threshold: float,
    ) -> str:
        """Add or replace a per-device voice fingerprint.

        Looks up an existing entry by ``device_key`` (case/whitespace-
        normalised). If present, replaces its embeddings/threshold and
        re-stamps ``enrolled_at``. Otherwise appends a new entry.

        Behaviour:
          - First fingerprint a user creates automatically becomes the
            default.
          - Returns the fingerprint id (new uuid for inserts, existing
            id for updates).
          - Also writes the legacy ``voice_embedding(s)`` fields when
            the default fingerprint is updated, so any reader still on
            the old fields keeps working through the rollout.
        """
        import uuid

        import numpy as np  # lazy — voice-server-only path

        if not embeddings:
            raise ValueError("upsert_voice_fingerprint requires at least one embedding")
        norm_key = self._normalize_device_key(device_key)
        if not norm_key:
            raise ValueError("device_key is required")
        label = (device_label or norm_key).strip() or norm_key

        normalized: list[list[float]] = []
        for i, emb in enumerate(embeddings):
            arr = np.asarray(emb, dtype=np.float32)
            if arr.shape != (192,):
                raise ValueError(
                    f"Embedding[{i}] expected shape (192,), got {arr.shape}"
                )
            normalized.append(arr.tolist())

        now = datetime.now(timezone.utc)
        try:
            doc = self.collection.find_one(
                {"user_id": user_id},
                {
                    "voice_fingerprints": 1,
                    "default_fingerprint_id": 1,
                },
            )
        except PyMongoError as exc:
            logger.error("Failed to read fingerprints for %s: %s", user_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch voice fingerprints",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        if not doc:
            raise NotFoundForUpdate(entity="User", entity_id=user_id)

        fingerprints: list[dict] = list(doc.get("voice_fingerprints") or [])
        default_id: Optional[str] = doc.get("default_fingerprint_id")

        fp_id: Optional[str] = None
        for entry in fingerprints:
            if entry.get("device_key") == norm_key:
                fp_id = entry["id"]
                entry["device_label"] = label
                entry["embeddings"] = normalized
                entry["threshold"] = float(threshold)
                entry["enrolled_at"] = now
                break

        if fp_id is None:
            fp_id = uuid.uuid4().hex
            fingerprints.append({
                "id": fp_id,
                "device_key": norm_key,
                "device_label": label,
                "embeddings": normalized,
                "threshold": float(threshold),
                "enrolled_at": now,
            })

        if default_id is None:
            default_id = fp_id

        update: dict = {
            "voice_fingerprints": fingerprints,
            "default_fingerprint_id": default_id,
            "voice_onboarding_complete": True,
            "updated_at": now,
        }
        # Legacy mirror — only when the default fingerprint changed, so
        # existing readers of voice_embedding(s) see the user's primary
        # voice for the gate fallback.
        if default_id == fp_id:
            update["voice_embeddings"] = normalized
            update["voice_embedding"] = normalized[0]
            update["voice_embedding_threshold"] = float(threshold)
            update["voice_enrolled_at"] = now

        try:
            self.collection.update_one(
                {"user_id": user_id},
                {"$set": update},
            )
            logger.info(
                "[SPEAKER-ID] Upserted fingerprint user=%s id=%s "
                "device_key=%s embeddings=%d default=%s",
                user_id, fp_id, norm_key, len(normalized), default_id == fp_id,
            )
        except PyMongoError as exc:
            logger.error("Failed to upsert fingerprint for %s: %s", user_id, exc)
            raise DatabaseError(
                operation="update_one",
                message="Failed to upsert voice fingerprint",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        return fp_id

    def list_voice_fingerprints(
        self, user_id: str,
    ) -> list[dict]:
        """Return fingerprint metadata for the settings UI.

        Excludes ``embeddings`` (large + not useful to the client).
        Each dict: ``id``, ``device_key``, ``device_label``,
        ``threshold``, ``enrolled_at``, ``is_default``.
        """
        try:
            doc = self.collection.find_one(
                {"user_id": user_id},
                {
                    "voice_fingerprints.id": 1,
                    "voice_fingerprints.device_key": 1,
                    "voice_fingerprints.device_label": 1,
                    "voice_fingerprints.threshold": 1,
                    "voice_fingerprints.enrolled_at": 1,
                    "default_fingerprint_id": 1,
                },
            )
        except PyMongoError as exc:
            logger.error("Failed to list fingerprints for %s: %s", user_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to list voice fingerprints",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        if not doc:
            return []
        default_id = doc.get("default_fingerprint_id")
        result: list[dict] = []
        for fp in (doc.get("voice_fingerprints") or []):
            result.append({
                "id": fp.get("id"),
                "device_key": fp.get("device_key"),
                "device_label": fp.get("device_label"),
                "threshold": float(fp.get("threshold", 0.3)),
                "enrolled_at": fp.get("enrolled_at"),
                "is_default": fp.get("id") == default_id,
            })
        return result

    def rename_voice_fingerprint(
        self, user_id: str, fingerprint_id: str, new_label: str,
    ) -> bool:
        """Rename a fingerprint's user-facing label. Device_key is not
        touched (it's the lookup key, not displayed)."""
        label = (new_label or "").strip()
        if not label:
            raise ValueError("new_label is required")
        now = datetime.now(timezone.utc)
        try:
            result = self.collection.update_one(
                {"user_id": user_id, "voice_fingerprints.id": fingerprint_id},
                {
                    "$set": {
                        "voice_fingerprints.$.device_label": label,
                        "updated_at": now,
                    }
                },
            )
            return result.modified_count > 0
        except PyMongoError as exc:
            logger.error(
                "Failed to rename fingerprint %s for %s: %s",
                fingerprint_id, user_id, exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to rename voice fingerprint",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def set_default_fingerprint(
        self, user_id: str, fingerprint_id: str,
    ) -> bool:
        """Make ``fingerprint_id`` the user's default fingerprint.

        The default is used at session start when the session arrives
        with no device_key, or with a device_key that doesn't match any
        enrolled fingerprint. Refuses to set a default that isn't on the
        user's fingerprint list.
        """
        now = datetime.now(timezone.utc)
        try:
            doc = self.collection.find_one(
                {"user_id": user_id},
                {"voice_fingerprints.id": 1, "voice_fingerprints.embeddings": 1,
                 "voice_fingerprints.threshold": 1},
            )
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message="Failed to read fingerprints",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        if not doc:
            return False
        match = None
        for fp in (doc.get("voice_fingerprints") or []):
            if fp.get("id") == fingerprint_id:
                match = fp
                break
        if match is None:
            raise NotFoundForUpdate(
                entity="VoiceFingerprint", entity_id=fingerprint_id,
            )

        update: dict = {
            "default_fingerprint_id": fingerprint_id,
            "updated_at": now,
        }
        # Refresh legacy mirror so the gate's back-compat read path also
        # sees the new default.
        if match.get("embeddings"):
            update["voice_embeddings"] = match["embeddings"]
            update["voice_embedding"] = match["embeddings"][0]
            update["voice_embedding_threshold"] = float(match.get("threshold", 0.3))

        try:
            result = self.collection.update_one(
                {"user_id": user_id}, {"$set": update},
            )
            return result.matched_count > 0
        except PyMongoError as exc:
            raise DatabaseError(
                operation="update_one",
                message="Failed to set default fingerprint",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def delete_voice_fingerprint(
        self, user_id: str, fingerprint_id: str,
    ) -> bool:
        """Remove a fingerprint.

        Refuses to delete the current default while other fingerprints
        remain — the caller must pick a new default first (settings UI
        enforces this). Deleting the last fingerprint clears
        ``default_fingerprint_id``.
        """
        now = datetime.now(timezone.utc)
        try:
            doc = self.collection.find_one(
                {"user_id": user_id},
                {"voice_fingerprints": 1, "default_fingerprint_id": 1},
            )
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message="Failed to read fingerprints",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        if not doc:
            return False
        fingerprints = list(doc.get("voice_fingerprints") or [])
        remaining = [fp for fp in fingerprints if fp.get("id") != fingerprint_id]
        if len(remaining) == len(fingerprints):
            return False  # not found

        default_id = doc.get("default_fingerprint_id")
        if default_id == fingerprint_id and remaining:
            raise ValueError(
                "Cannot delete the default fingerprint while other "
                "fingerprints exist — set a new default first.",
            )

        update: dict = {"voice_fingerprints": remaining, "updated_at": now}
        if not remaining:
            # Last fingerprint gone — clear all related state, including
            # the legacy mirror fields so the gate doesn't fall back to
            # stale embeddings.
            update["default_fingerprint_id"] = None
            update["voice_embeddings"] = None
            update["voice_embedding"] = None
            update["voice_embedding_threshold"] = None
            update["voice_enrolled_at"] = None

        try:
            result = self.collection.update_one(
                {"user_id": user_id}, {"$set": update},
            )
            return result.matched_count > 0
        except PyMongoError as exc:
            raise DatabaseError(
                operation="update_one",
                message="Failed to delete voice fingerprint",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def get_voice_fingerprint_for_device(
        self, user_id: str, device_key: Optional[str],
    ) -> Optional[VoiceEmbeddingRecord]:
        """Pick the fingerprint matching ``device_key`` for this session.

        Lookup order:
          1. Exact match on normalised ``device_key``.
          2. The user's ``default_fingerprint_id``.
          3. ``None`` — the gate fails open (no enrollment).

        Returns a ``VoiceEmbeddingRecord`` so callers stay agnostic to
        which fingerprint won.
        """
        import numpy as np  # lazy — voice-server-only path

        norm_key = self._normalize_device_key(device_key)
        try:
            doc = self.collection.find_one(
                {"user_id": user_id},
                {
                    "voice_fingerprints": 1,
                    "default_fingerprint_id": 1,
                    # Legacy fallback for users not yet migrated.
                    "voice_embeddings": 1,
                    "voice_embedding": 1,
                    "voice_embedding_threshold": 1,
                    "voice_enrolled_at": 1,
                },
            )
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch fingerprint by device",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
        if not doc:
            return None

        fingerprints = list(doc.get("voice_fingerprints") or [])
        chosen: Optional[dict] = None
        if fingerprints:
            if norm_key:
                for fp in fingerprints:
                    if fp.get("device_key") == norm_key:
                        chosen = fp
                        break
            if chosen is None:
                default_id = doc.get("default_fingerprint_id")
                for fp in fingerprints:
                    if fp.get("id") == default_id:
                        chosen = fp
                        break
                if chosen is None:
                    chosen = fingerprints[0]

        if chosen is not None:
            embs = [np.asarray(e, dtype=np.float32) for e in (chosen.get("embeddings") or [])]
            if not embs:
                return None
            logger.info(
                "[SPEAKER-ID] Loaded fingerprint id=%s device_key=%s "
                "label=%r for user=%s (requested device_key=%r)",
                chosen.get("id"), chosen.get("device_key"),
                chosen.get("device_label"), user_id, norm_key,
            )
            return VoiceEmbeddingRecord(
                embeddings=embs,
                threshold=float(chosen.get("threshold", 0.3)),
                enrolled_at=chosen.get("enrolled_at"),
            )

        # Legacy fallback: unmigrated user — try voice_embedding(s) fields.
        legacy_embs: list = []
        raw_topk = doc.get("voice_embeddings")
        if raw_topk:
            legacy_embs.extend(np.asarray(e, dtype=np.float32) for e in raw_topk)
        else:
            raw_single = doc.get("voice_embedding")
            if raw_single:
                legacy_embs.append(np.asarray(raw_single, dtype=np.float32))
        if not legacy_embs:
            return None
        return VoiceEmbeddingRecord(
            embeddings=legacy_embs,
            threshold=float(doc.get("voice_embedding_threshold", 0.3)),
            enrolled_at=doc.get("voice_enrolled_at"),
        )

    def get_voice_embedding(self, user_id: str) -> Optional[VoiceEmbeddingRecord]:
        """Return the user's default voice fingerprint, or None.

        Back-compat shim for callers that don't have a ``device_key``.
        Equivalent to ``get_voice_fingerprint_for_device(user_id, None)``
        — picks the default fingerprint, falling back to the legacy
        single-vector fields when the user hasn't been migrated yet.
        """
        return self.get_voice_fingerprint_for_device(user_id, None)

    def get_or_create(
        self,
        user_id: str,
        email: Optional[str] = None,
        timezone_str: Optional[str] = None,
        display_name: Optional[str] = None,
    ) -> tuple[User, bool]:
        """Get existing user or create a new one. Returns (user, created)."""
        existing = self.get_by_user_id(user_id)
        if existing is not None:
            return existing, False

        user = User(
            user_id=user_id,
            email=email,
            timezone=timezone_str,
            display_name=display_name,
        )
        self.create(user)
        return user, True
