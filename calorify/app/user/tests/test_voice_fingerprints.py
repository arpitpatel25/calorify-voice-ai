"""Tests for the per-device voice-fingerprint storage on UserRepository.

These cover the surface the multi-device speaker-ID flow depends on:
upsert by device_key, listing, renaming, default-switching, delete
semantics (refuse-while-default-and-others-exist, clear-all-on-last),
device-key normalisation, and the device-keyed lookup path used by
the session factory.
"""

from __future__ import annotations

from datetime import datetime, timezone

import mongomock
import numpy as np
import pytest

from calorify.app.user.repository import UserRepository
from calorify.app.user.schema import User, VoiceFingerprint


def _new_db_with_user(user_id: str = "u1"):
    db = mongomock.MongoClient().db
    db["User"].insert_one({
        "user_id": user_id,
        "voice_fingerprints": [],
        "default_fingerprint_id": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    })
    return db


def _rand_embeddings(n: int = 3) -> list[np.ndarray]:
    embs = [np.random.randn(192).astype(np.float32) for _ in range(n)]
    return [e / np.linalg.norm(e) for e in embs]


class TestSchemaRoundTrip:
    def test_voice_fingerprint_serialises_and_back(self):
        fp = VoiceFingerprint(
            id="abc", device_key="airpods-pro", device_label="AirPods Pro",
            embeddings=[[0.1] * 192], threshold=0.3,
            enrolled_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        user = User(
            user_id="u1", voice_fingerprints=[fp], default_fingerprint_id="abc",
        )
        doc = user.to_mongo()
        assert doc["voice_fingerprints"][0]["device_key"] == "airpods-pro"
        assert doc["default_fingerprint_id"] == "abc"

        roundtrip = User.from_mongo(doc)
        assert len(roundtrip.voice_fingerprints) == 1
        assert roundtrip.voice_fingerprints[0].device_label == "AirPods Pro"


class TestUpsertVoiceFingerprint:
    def test_first_fingerprint_becomes_default(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        fp_id = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods-pro", device_label="AirPods Pro",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        doc = db["User"].find_one({"user_id": "u1"})
        assert doc["default_fingerprint_id"] == fp_id

    def test_device_key_is_normalised(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="  AirPods Pro  ", device_label="AirPods Pro",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        fingerprints = repo.list_voice_fingerprints("u1")
        assert fingerprints[0]["device_key"] == "airpods-pro"

    def test_repeat_upsert_replaces_in_place(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        first_id = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods-pro", device_label="AirPods Pro",
            embeddings=_rand_embeddings(3), threshold=0.3,
        )
        second_id = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods-pro", device_label="AirPods Pro v2",
            embeddings=_rand_embeddings(5), threshold=0.35,
        )
        assert first_id == second_id  # same fingerprint, new content

        fingerprints = repo.list_voice_fingerprints("u1")
        assert len(fingerprints) == 1
        assert fingerprints[0]["device_label"] == "AirPods Pro v2"
        assert fingerprints[0]["threshold"] == 0.35

    def test_empty_embeddings_rejected(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        with pytest.raises(ValueError, match="at least one"):
            repo.upsert_voice_fingerprint(
                user_id="u1", device_key="airpods-pro",
                device_label="AirPods Pro",
                embeddings=[], threshold=0.3,
            )

    def test_wrong_embedding_shape_rejected(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        with pytest.raises(ValueError, match=r"shape \(192,\)"):
            repo.upsert_voice_fingerprint(
                user_id="u1", device_key="airpods-pro",
                device_label="AirPods Pro",
                embeddings=[np.random.randn(64).astype(np.float32)],
                threshold=0.3,
            )

    def test_missing_device_key_rejected(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        with pytest.raises(ValueError, match="device_key"):
            repo.upsert_voice_fingerprint(
                user_id="u1", device_key="   ", device_label="x",
                embeddings=_rand_embeddings(), threshold=0.3,
            )


class TestListVoiceFingerprints:
    def test_marks_default_correctly(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        a = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        b = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        items = repo.list_voice_fingerprints("u1")
        by_id = {x["id"]: x for x in items}
        assert by_id[a]["is_default"] is True
        assert by_id[b]["is_default"] is False

    def test_returns_empty_for_unknown_user(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        assert repo.list_voice_fingerprints("ghost") == []


class TestRenameAndSetDefault:
    def test_rename(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        fp_id = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        assert repo.rename_voice_fingerprint("u1", fp_id, "Daily Driver") is True
        items = repo.list_voice_fingerprints("u1")
        assert items[0]["device_label"] == "Daily Driver"

    def test_rename_empty_label_rejected(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        fp_id = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        with pytest.raises(ValueError):
            repo.rename_voice_fingerprint("u1", fp_id, "   ")

    def test_set_default_switch(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        a = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        b = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        assert repo.set_default_fingerprint("u1", b) is True
        items = {x["id"]: x for x in repo.list_voice_fingerprints("u1")}
        assert items[b]["is_default"] is True
        assert items[a]["is_default"] is False


class TestDeleteVoiceFingerprint:
    def test_refuses_to_delete_default_with_siblings(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        default = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        with pytest.raises(ValueError, match="default"):
            repo.delete_voice_fingerprint("u1", default)

    def test_delete_after_switch_succeeds(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        a = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        b = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        repo.set_default_fingerprint("u1", b)
        assert repo.delete_voice_fingerprint("u1", a) is True
        items = repo.list_voice_fingerprints("u1")
        assert len(items) == 1 and items[0]["id"] == b

    def test_delete_last_clears_default_and_legacy_mirror(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        a = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(), threshold=0.3,
        )
        assert repo.delete_voice_fingerprint("u1", a) is True

        doc = db["User"].find_one({"user_id": "u1"})
        assert doc["voice_fingerprints"] == []
        assert doc["default_fingerprint_id"] is None
        assert doc["voice_embeddings"] is None
        assert doc["voice_embedding"] is None

    def test_unknown_id_returns_false(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        assert repo.delete_voice_fingerprint("u1", "no-such-id") is False


class TestGetForDevice:
    def test_exact_device_match(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(3), threshold=0.3,
        )
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(2), threshold=0.3,
        )
        rec = repo.get_voice_fingerprint_for_device("u1", "realme")
        assert rec is not None
        assert len(rec.embeddings) == 2

    def test_unknown_device_falls_back_to_default(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        a = repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(3), threshold=0.3,
        )
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="realme", device_label="Realme",
            embeddings=_rand_embeddings(2), threshold=0.3,
        )
        rec = repo.get_voice_fingerprint_for_device("u1", "wired-headphones")
        assert rec is not None
        assert len(rec.embeddings) == 3  # default = airpods

    def test_none_device_key_returns_default(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        repo.upsert_voice_fingerprint(
            user_id="u1", device_key="airpods", device_label="AirPods",
            embeddings=_rand_embeddings(3), threshold=0.3,
        )
        rec = repo.get_voice_fingerprint_for_device("u1", None)
        assert rec is not None
        assert len(rec.embeddings) == 3

    def test_legacy_user_fallback(self):
        # User predates the migration — only legacy voice_embeddings field.
        db = _new_db_with_user()
        db["User"].update_one(
            {"user_id": "u1"},
            {"$set": {
                "voice_embeddings": [[0.1] * 192],
                "voice_embedding_threshold": 0.3,
                "voice_enrolled_at": datetime(2025, 12, 1, tzinfo=timezone.utc),
            }},
        )
        repo = UserRepository(db)
        rec = repo.get_voice_fingerprint_for_device("u1", "airpods")
        assert rec is not None
        assert len(rec.embeddings) == 1

    def test_no_enrollment_returns_none(self):
        db = _new_db_with_user()
        repo = UserRepository(db)
        assert repo.get_voice_fingerprint_for_device("u1", "airpods") is None
