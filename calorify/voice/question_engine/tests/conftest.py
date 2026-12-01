"""
Test configuration for Question Engine pipeline tests.

Sets up an isolated test database (calorify_arpit_test) on the same Atlas
cluster. Reuses the same test DB as pattern discovery tests.

Usage:
    cd calorify_ai/
    python -m calorify.voice.question_engine.tests.test_pipeline

Required env vars (set in .env.dev or export before running):
    MONGODB_ATLAS_USER_PASSWORD
    OPENAI_API_KEY  (only for phases that use LLM, not --seed-only)
"""

from __future__ import annotations

import logging
import os

from pymongo import MongoClient
from pymongo.database import Database

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Test database config
# ---------------------------------------------------------------------------

TEST_DB_NAME = "calorify_arpit_test"
TEST_USER_ID = "test_user_question_engine_001"


def get_test_db() -> tuple[MongoClient, Database]:
    """Create a MongoClient and return (client, test_db).

    Reads connection credentials from environment variables (same ones
    used by the main app).
    """
    password = os.environ.get("MONGODB_ATLAS_USER_PASSWORD", "")
    host = os.environ.get(
        "MONGODB_CLUSTER_HOST", ""
    )
    user = os.environ.get("MONGODB_CLUSTER_USER", "")

    if not password:
        raise RuntimeError(
            "Missing MONGODB_ATLAS_USER_PASSWORD env var. "
            "Run: set -a && source .env.dev && set +a"
        )

    uri = (
        f"mongodb+srv://{user}:{password}@{host}/{TEST_DB_NAME}"
        f"?retryWrites=true&w=majority"
    )

    client = MongoClient(uri)
    db = client[TEST_DB_NAME]
    logger.info("Connected to test database: %s", TEST_DB_NAME)
    return client, db


def drop_test_db(client: MongoClient) -> None:
    """Drop the entire test database — call after tests complete."""
    client.drop_database(TEST_DB_NAME)
    logger.info("Dropped test database: %s", TEST_DB_NAME)


def cleanup_test_collections(db: Database) -> None:
    """Drop all collections in the test database (lighter than dropping DB)."""
    for name in db.list_collection_names():
        db.drop_collection(name)
    logger.info("Cleaned all collections in: %s", TEST_DB_NAME)
