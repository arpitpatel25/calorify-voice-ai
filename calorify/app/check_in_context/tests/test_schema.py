"""Tests for CheckInContextState Mongo serialisation.

Specifically covers the ``_id`` ObjectId -> str conversion that my
orchestrator tests missed (they mocked the repo layer and never
exercised a real Mongo document).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from bson import ObjectId

from calorify.app.check_in_context.schema import (
    CheckInContextState,
    CheckInContextStatus,
)


class TestFromMongo:
    def test_raw_mongo_doc_with_objectid_validates(self):
        """The exact doc shape Mongo returns must parse without error."""
        doc = {
            "_id": ObjectId("69e4e6a3cc52010e9d9669dd"),
            "user_id": "u1",
            "status": "ready",
            "ready_at": datetime(2026, 4, 19, 14, 0, tzinfo=timezone.utc),
            "context": {"mode": "standard", "user": {"user_id": "u1"}},
            "attempt_count": 1,
            "reason": "login",
            "updated_at": datetime(2026, 4, 19, 14, 0, tzinfo=timezone.utc),
        }
        state = CheckInContextState.from_mongo(doc)
        assert state.user_id == "u1"
        assert state.status == CheckInContextStatus.READY
        assert state.id == "69e4e6a3cc52010e9d9669dd"
        assert state.context["user"]["user_id"] == "u1"

    def test_string_id_also_works(self):
        """Passing an already-string _id (e.g. from an earlier conversion) is fine."""
        doc = {
            "_id": "69e4e6a3cc52010e9d9669dd",
            "user_id": "u1",
            "status": "pending",
        }
        state = CheckInContextState.from_mongo(doc)
        assert state.id == "69e4e6a3cc52010e9d9669dd"

    def test_no_id_field(self):
        """Documents without _id (e.g. hand-built for tests) still validate."""
        doc = {"user_id": "u1", "status": "pending"}
        state = CheckInContextState.from_mongo(doc)
        assert state.id is None
        assert state.user_id == "u1"

    def test_none_raises(self):
        with pytest.raises(ValueError, match="Cannot construct"):
            CheckInContextState.from_mongo(None)  # type: ignore[arg-type]

    def test_naive_datetimes_from_mongo_become_utc_aware(self):
        """pymongo returns naive datetimes by default; from_mongo must
        attach UTC so arithmetic against datetime.now(timezone.utc) works.
        """
        naive_ready = datetime(2026, 4, 19, 14, 30)  # no tzinfo
        doc = {
            "user_id": "u1",
            "status": "ready",
            "ready_at": naive_ready,
            "enqueued_at": datetime(2026, 4, 19, 14, 29),
            "started_at": datetime(2026, 4, 19, 14, 29, 30),
            "updated_at": datetime(2026, 4, 19, 14, 30),
        }
        state = CheckInContextState.from_mongo(doc)
        assert state.ready_at is not None
        assert state.ready_at.tzinfo is timezone.utc
        assert state.enqueued_at.tzinfo is timezone.utc
        assert state.started_at.tzinfo is timezone.utc
        assert state.updated_at.tzinfo is timezone.utc

        # The original arithmetic that was crashing in prod now works:
        now = datetime.now(timezone.utc)
        delta = now - state.ready_at
        assert delta.total_seconds() > 0

    def test_already_aware_datetimes_are_left_alone(self):
        aware_ready = datetime(2026, 4, 19, 14, 30, tzinfo=timezone.utc)
        doc = {"user_id": "u1", "status": "ready", "ready_at": aware_ready}
        state = CheckInContextState.from_mongo(doc)
        assert state.ready_at == aware_ready
        assert state.ready_at.tzinfo is timezone.utc


class TestToMongo:
    def test_with_id_serializes_as_objectid(self):
        state = CheckInContextState(
            id="69e4e6a3cc52010e9d9669dd",
            user_id="u1",
            status=CheckInContextStatus.READY,
        )
        doc = state.to_mongo()
        assert isinstance(doc["_id"], ObjectId)
        assert str(doc["_id"]) == "69e4e6a3cc52010e9d9669dd"
        assert doc["user_id"] == "u1"

    def test_without_id_omits_field(self):
        state = CheckInContextState(user_id="u1")
        doc = state.to_mongo()
        assert "_id" not in doc
        assert "id" not in doc
