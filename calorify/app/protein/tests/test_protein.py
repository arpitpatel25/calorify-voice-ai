import mongomock
import pytest
from calorify.app.protein.repository import ProteinRepository
from calorify.app.protein.service import (
    get_protein_history,
    get_protein_progress,
    remove_protein_for_event,
    set_protein_target,
    update_daily_protein,
)


@pytest.fixture
def db():
    client = mongomock.MongoClient()
    return client["test_db"]


class TestProteinRepository:
    def test_add_meal_protein(self, db):
        repo = ProteinRepository(db)
        repo.add_meal_protein("user1", "2026-03-27", "event1", 25.0)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": "2026-03-27"})
        assert doc is not None
        assert doc["total_protein_g"] == 25.0
        assert len(doc["meal_entries"]) == 1
        assert doc["meal_entries"][0]["event_id"] == "event1"

    def test_multiple_meals_accumulate(self, db):
        repo = ProteinRepository(db)
        repo.add_meal_protein("user1", "2026-03-27", "event1", 25.0)
        repo.add_meal_protein("user1", "2026-03-27", "event2", 30.0)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": "2026-03-27"})
        assert doc["total_protein_g"] == 55.0
        assert len(doc["meal_entries"]) == 2

    def test_remove_meal_protein(self, db):
        repo = ProteinRepository(db)
        repo.add_meal_protein("user1", "2026-03-27", "event1", 25.0)
        repo.add_meal_protein("user1", "2026-03-27", "event2", 30.0)
        repo.remove_meal_protein("user1", "2026-03-27", "event1")
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": "2026-03-27"})
        assert doc["total_protein_g"] == 30.0
        assert len(doc["meal_entries"]) == 1

    def test_target_met(self, db):
        repo = ProteinRepository(db)
        # Set a target first
        db["DailyProteinTracking"].insert_one({
            "user_id": "user1",
            "date": "2026-03-27",
            "total_protein_g": 0,
            "target_protein_g": 50.0,
            "target_met": False,
            "meal_entries": [],
        })
        repo.add_meal_protein("user1", "2026-03-27", "event1", 55.0)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": "2026-03-27"})
        assert doc["target_met"] is True

    def test_remove_nonexistent_meal(self, db):
        repo = ProteinRepository(db)
        # Should not raise
        repo.remove_meal_protein("user1", "2026-03-27", "event_nonexistent")


class TestProteinTarget:
    def test_set_target(self, db):
        repo = ProteinRepository(db)
        # Repository now requires the caller to pass the local-date key —
        # service layer does this via ``user_local_date_str``. In tests we
        # pass a fixed date so the assertion below can find the doc.
        repo.set_target("user1", 120.0, "2026-04-11")
        assert repo.get_target("user1") == 120.0
        doc = db["DailyProteinTracking"].find_one(
            {"user_id": "user1", "date": "2026-04-11"},
        )
        assert doc["target_protein_g"] == 120.0

    def test_target_inherited_on_new_day(self, db):
        """When user has a stored target, new daily records inherit it."""
        repo = ProteinRepository(db)
        repo.set_target("user1", 120.0, "2026-04-11")
        # Add a meal — the upserted record should get the target
        repo.add_meal_protein("user1", "2026-04-01", "event1", 30.0)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": "2026-04-01"})
        assert doc["target_protein_g"] == 120.0

    def test_set_target_service(self, db):
        set_protein_target("user1", 150.0, db)
        repo = ProteinRepository(db)
        assert repo.get_target("user1") == 150.0

    def test_target_met_updates_on_set(self, db):
        """If user already has 130g and sets target to 120g, target_met flips."""
        repo = ProteinRepository(db)
        today = "2026-04-11"
        repo.add_meal_protein("user1", today, "event1", 130.0)
        repo.set_target("user1", 120.0, today)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1", "date": today})
        assert doc["target_met"] is True


class TestProteinProgress:
    def test_progress_no_data(self, db):
        result = get_protein_progress("user1", db)
        assert result["consumed_g"] == 0.0
        assert result["target_g"] is None
        assert result["target_met"] is False
        assert result["progress_percentage"] == 0.0

    def test_progress_with_meals(self, db):
        update_daily_protein("user1", "event1", 40.0, db)
        update_daily_protein("user1", "event2", 30.0, db)
        set_protein_target("user1", 120.0, db)
        result = get_protein_progress("user1", db)
        assert result["consumed_g"] == 70.0
        assert result["target_g"] == 120.0
        assert result["target_met"] is False
        assert 55 < result["progress_percentage"] < 60  # ~58.3%
        assert result["meal_count"] == 2

    def test_progress_target_met(self, db):
        set_protein_target("user1", 50.0, db)
        update_daily_protein("user1", "event1", 60.0, db)
        result = get_protein_progress("user1", db)
        assert result["target_met"] is True
        assert result["progress_percentage"] == 100.0  # capped at 100


class TestProteinHistory:
    def test_history_empty(self, db):
        result = get_protein_history("user1", 7, db)
        assert result == []

    def test_history_with_data(self, db):
        """History returns everything within the rolling 14-day window.

        Dates must be computed relative to ``now`` — hardcoding absolute
        calendar dates breaks as soon as the test's authoring day drifts
        outside the window, so we always seed days 1/2/3 days ago.
        """
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        d1 = (now - timedelta(days=3)).strftime("%Y-%m-%d")
        d2 = (now - timedelta(days=2)).strftime("%Y-%m-%d")
        d3 = (now - timedelta(days=1)).strftime("%Y-%m-%d")

        repo = ProteinRepository(db)
        repo.add_meal_protein("user1", d1, "e1", 40.0)
        repo.add_meal_protein("user1", d2, "e2", 55.0)
        repo.add_meal_protein("user1", d3, "e3", 30.0)
        result = get_protein_history("user1", 14, db)
        assert len(result) == 3
        assert result[0]["date"] == d1
        assert result[0]["consumed_g"] == 40.0
        assert result[2]["consumed_g"] == 30.0


class TestProteinRemoval:
    def test_remove_protein_adjusts_total(self, db):
        from datetime import datetime, timezone
        update_daily_protein("user1", "event1", 40.0, db)
        update_daily_protein("user1", "event2", 30.0, db)
        event_date = datetime.now(timezone.utc)
        remove_protein_for_event("user1", "event1", event_date, db)
        result = get_protein_progress("user1", db)
        assert result["consumed_g"] == 30.0
        assert result["meal_count"] == 1


class TestProteinService:
    def test_update_daily_protein(self, db):
        update_daily_protein("user1", "event1", 25.0, db)
        doc = db["DailyProteinTracking"].find_one({"user_id": "user1"})
        assert doc is not None
        assert doc["total_protein_g"] == 25.0
