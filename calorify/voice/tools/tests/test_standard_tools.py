"""
Tests for the 5 standard mode tools.

These tools hit MongoDB, so we use mocked DB collections.
Tests verify: parameter validation, query construction, error handling,
and correct result formatting.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from calorify.app.conversation.schema import ConversationMode
from calorify.voice.tools.executor import ToolExecutor


@pytest.fixture
def mock_db():
    """Create a mock DB that returns configurable results."""
    db = MagicMock()
    return db


@pytest.fixture
def executor(mock_db):
    return ToolExecutor(
        db=mock_db, user_id="user1",
        mode=ConversationMode.STANDARD,
    )


# =================================================================
# fetch_memory
# =================================================================


class TestFetchMemory:
    def test_valid_module(self, executor, mock_db):
        mock_db.__getitem__.return_value.find_one.return_value = {
            "user_id": "user1",
            "baselines": {"calories_usual": 2200},
            "templates": {},
        }
        r = executor.execute("fetch_memory", {"module": "nutrition"})
        assert r["module"] == "nutrition"
        assert r["data"] is not None
        # Verify correct collection was queried
        mock_db.__getitem__.assert_called_with("NutritionMemory")

    def test_invalid_module(self, executor):
        r = executor.execute("fetch_memory", {"module": "nonexistent"})
        assert r["is_error"] is True
        assert "Unknown module" in r["error"]

    def test_no_memory_found(self, executor, mock_db):
        mock_db.__getitem__.return_value.find_one.return_value = None
        r = executor.execute("fetch_memory", {"module": "sleep"})
        assert r["data"] is None
        assert "No memory found" in r["message"]

    def test_missing_module_param(self, executor):
        r = executor.execute("fetch_memory", {})
        assert r["is_error"] is True

    def test_db_error(self, executor, mock_db):
        mock_db.__getitem__.return_value.find_one.side_effect = Exception("DB down")
        r = executor.execute("fetch_memory", {"module": "nutrition"})
        assert r["is_error"] is True

    def test_all_valid_modules(self, executor, mock_db):
        """Ensure all 16 module names are accepted."""
        mock_db.__getitem__.return_value.find_one.return_value = {"test": True}
        modules = [
            "nutrition", "supplements", "caffeine", "alcohol", "training",
            "competition", "sleep", "recovery", "energy", "mental_state",
            "menstrual_cycle", "illness", "injury", "contextual",
            "body_composition", "hunger_satiety",
        ]
        for module in modules:
            r = executor.execute("fetch_memory", {"module": module})
            assert "is_error" not in r, f"Module '{module}' failed"


# =================================================================
# query_recent_events
# =================================================================


class TestQueryRecentEvents:
    def _setup_cursor(self, mock_db, events):
        """Configure mock DB to return events from a cursor chain."""
        cursor = MagicMock()
        cursor.sort.return_value = cursor
        cursor.limit.return_value = iter(events)
        mock_db.__getitem__.return_value.find.return_value = cursor
        return cursor

    def test_single_collection(self, executor, mock_db):
        events = [
            {"user_id": "user1", "event_date": datetime(2024, 3, 8, 12, 0, tzinfo=timezone.utc), "meal_type": "lunch"},
        ]
        self._setup_cursor(mock_db, events)
        r = executor.execute("query_recent_events", {"collections": ["CalorieEvent"]})
        assert r["count"] == 1
        assert r["collections_queried"] == ["CalorieEvent"]

    def test_multiple_collections(self, executor, mock_db):
        events = [
            {"user_id": "user1", "event_date": datetime(2024, 3, 8, tzinfo=timezone.utc)},
        ]
        self._setup_cursor(mock_db, events)
        r = executor.execute("query_recent_events", {
            "collections": ["CalorieEvent", "TrainingEvent"],
        })
        assert r["collections_queried"] == ["CalorieEvent", "TrainingEvent"]

    def test_invalid_collection(self, executor):
        r = executor.execute("query_recent_events", {"collections": ["HackerTable"]})
        assert r["is_error"] is True
        assert "Invalid" in r["error"]

    def test_mixed_valid_invalid_collections(self, executor):
        r = executor.execute("query_recent_events", {
            "collections": ["CalorieEvent", "HackerTable"],
        })
        assert r["is_error"] is True

    def test_empty_collections(self, executor):
        r = executor.execute("query_recent_events", {"collections": []})
        assert r["is_error"] is True

    def test_days_back_capped(self, executor, mock_db):
        """days_back should be capped at 14."""
        self._setup_cursor(mock_db, [])
        r = executor.execute("query_recent_events", {
            "collections": ["SleepEvent"], "days_back": 100,
        })
        assert r["days_back"] == 14

    def test_limit_capped(self, executor, mock_db):
        """Limit should be capped at 50."""
        events = [{"event_date": datetime(2024, 1, 1, tzinfo=timezone.utc)}] * 100
        self._setup_cursor(mock_db, events)
        r = executor.execute("query_recent_events", {
            "collections": ["CalorieEvent"], "limit": 200,
        })
        # The code caps at 50, but mock returns more — code slices
        assert r["count"] <= 50

    def test_db_error(self, executor, mock_db):
        mock_db.__getitem__.return_value.find.side_effect = Exception("timeout")
        r = executor.execute("query_recent_events", {"collections": ["SleepEvent"]})
        assert r["is_error"] is True

    def test_datetime_converted_to_iso(self, executor, mock_db):
        """Datetime values should be converted to ISO strings for LLM readability."""
        dt = datetime(2024, 3, 8, 12, 30, tzinfo=timezone.utc)
        self._setup_cursor(mock_db, [{"event_date": dt, "user_id": "user1"}])
        r = executor.execute("query_recent_events", {"collections": ["CalorieEvent"]})
        # event_date should now be a string
        assert isinstance(r["events"][0]["event_date"], str)


# =================================================================
# calculate_average
# =================================================================


class TestCalculateAverage:
    def _setup_aggregate(self, mock_db, results):
        mock_db.__getitem__.return_value.aggregate.return_value = results

    def test_basic(self, executor, mock_db):
        self._setup_aggregate(mock_db, [
            {"_id": None, "average": 7.5, "min": 6.0, "max": 9.0, "count": 14},
        ])
        r = executor.execute("calculate_average", {
            "collection": "SleepEvent",
            "field": "duration_hours",
        })
        assert r["average"] == 7.5
        assert r["min"] == 6.0
        assert r["max"] == 9.0
        assert r["count"] == 14

    def test_no_data(self, executor, mock_db):
        self._setup_aggregate(mock_db, [])
        r = executor.execute("calculate_average", {
            "collection": "SleepEvent",
            "field": "duration_hours",
        })
        assert r["count"] == 0
        assert "No data found" in r["message"]

    def test_invalid_collection(self, executor):
        r = executor.execute("calculate_average", {
            "collection": "FakeCollection",
            "field": "x",
        })
        assert r["is_error"] is True

    def test_missing_params(self, executor):
        r = executor.execute("calculate_average", {})
        assert r["is_error"] is True

    def test_days_back_capped(self, executor, mock_db):
        self._setup_aggregate(mock_db, [])
        r = executor.execute("calculate_average", {
            "collection": "SleepEvent",
            "field": "duration_hours",
            "days_back": 999,
        })
        assert r["period_days"] == 30  # Max is 30 for averages

    def test_db_error(self, executor, mock_db):
        mock_db.__getitem__.return_value.aggregate.side_effect = Exception("boom")
        r = executor.execute("calculate_average", {
            "collection": "SleepEvent", "field": "duration_hours",
        })
        assert r["is_error"] is True


# =================================================================
# compare_periods
# =================================================================


class TestComparePeriods:
    def _setup_aggregate(self, mock_db, results):
        mock_db.__getitem__.return_value.aggregate.return_value = results

    def test_basic(self, executor, mock_db):
        # First call returns period 1, second call returns period 2
        mock_db.__getitem__.return_value.aggregate.side_effect = [
            [{"_id": None, "average": 8.0, "count": 7}],
            [{"_id": None, "average": 7.0, "count": 7}],
        ]
        r = executor.execute("compare_periods", {
            "collection": "SleepEvent",
            "field": "duration_hours",
            "period_1": {"label": "this week", "days_back_start": 0, "days_back_end": 7},
            "period_2": {"label": "last week", "days_back_start": 7, "days_back_end": 14},
        })
        assert r["period_1"]["average"] == 8.0
        assert r["period_2"]["average"] == 7.0
        assert r["change_pct"] == 14.3  # (8-7)/7 * 100

    def test_missing_periods(self, executor):
        r = executor.execute("compare_periods", {
            "collection": "SleepEvent", "field": "duration_hours",
        })
        assert r["is_error"] is True

    def test_invalid_collection(self, executor):
        r = executor.execute("compare_periods", {
            "collection": "FakeTable",
            "field": "x",
            "period_1": {"days_back_start": 0, "days_back_end": 7},
            "period_2": {"days_back_start": 7, "days_back_end": 14},
        })
        assert r["is_error"] is True

    def test_no_data_one_period(self, executor, mock_db):
        mock_db.__getitem__.return_value.aggregate.side_effect = [
            [{"_id": None, "average": 8.0, "count": 7}],
            [],  # No data for period 2
        ]
        r = executor.execute("compare_periods", {
            "collection": "SleepEvent",
            "field": "duration_hours",
            "period_1": {"label": "this week", "days_back_start": 0, "days_back_end": 7},
            "period_2": {"label": "last week", "days_back_start": 7, "days_back_end": 14},
        })
        assert r["period_2"]["average"] is None
        assert r["change_pct"] is None


# =================================================================
# find_correlation
# =================================================================


class TestFindCorrelation:
    def test_insufficient_data(self, executor, mock_db):
        # Return only 2 days of data — below minimum
        mock_db.__getitem__.return_value.aggregate.side_effect = [
            [{"_id": "2024-03-07", "avg_value": 300}, {"_id": "2024-03-08", "avg_value": 200}],
            [{"_id": "2024-03-07", "avg_value": 7.0}, {"_id": "2024-03-08", "avg_value": 8.0}],
        ]
        r = executor.execute("find_correlation", {
            "metric_a": {"collection": "CaffeineEvent", "field": "total_mg"},
            "metric_b": {"collection": "SleepEvent", "field": "duration_hours"},
        })
        assert r["strength"] == "insufficient_data"

    def test_with_enough_data(self, executor, mock_db):
        # 7 days of perfectly correlated data
        days_a = [{"_id": f"2024-03-0{i}", "avg_value": float(i)} for i in range(1, 8)]
        days_b = [{"_id": f"2024-03-0{i}", "avg_value": float(i) * 2} for i in range(1, 8)]
        mock_db.__getitem__.return_value.aggregate.side_effect = [days_a, days_b]
        r = executor.execute("find_correlation", {
            "metric_a": {"collection": "CaffeineEvent", "field": "total_mg"},
            "metric_b": {"collection": "SleepEvent", "field": "duration_hours"},
        })
        assert r["correlation"] is not None
        assert r["strength"] == "strong"
        assert r["direction"] == "positive"
        assert r["data_points"] == 7

    def test_missing_metrics(self, executor):
        r = executor.execute("find_correlation", {})
        assert r["is_error"] is True

    def test_invalid_collection(self, executor):
        r = executor.execute("find_correlation", {
            "metric_a": {"collection": "FakeTable", "field": "x"},
            "metric_b": {"collection": "SleepEvent", "field": "y"},
        })
        assert r["is_error"] is True

    def test_db_error(self, executor, mock_db):
        mock_db.__getitem__.return_value.aggregate.side_effect = Exception("timeout")
        r = executor.execute("find_correlation", {
            "metric_a": {"collection": "CaffeineEvent", "field": "total_mg"},
            "metric_b": {"collection": "SleepEvent", "field": "duration_hours"},
        })
        assert r["is_error"] is True
