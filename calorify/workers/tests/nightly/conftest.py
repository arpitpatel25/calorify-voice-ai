"""
Test configuration for Nightly Job tests.

Reuses the same test database as post-conversation tests.
"""

from __future__ import annotations

import logging
import os

from pymongo import MongoClient
from pymongo.database import Database

logger = logging.getLogger(__name__)

TEST_DB_NAME = "calorify_arpit_test"
TEST_USER_ID = "test_user_nightly_001"
TEST_USER_ID_EDGE = "test_user_nightly_edge_001"


def get_test_db() -> tuple[MongoClient, Database]:
    """Create a MongoClient and return (client, test_db)."""
    password = os.environ.get("MONGODB_ATLAS_USER_PASSWORD", "")
    host = os.environ.get("MONGODB_CLUSTER_HOST", "")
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
    """Drop the entire test database."""
    client.drop_database(TEST_DB_NAME)
    logger.info("Dropped test database: %s", TEST_DB_NAME)


def cleanup_test_collections(db: Database) -> None:
    """Drop all collections in the test database."""
    for name in db.list_collection_names():
        db.drop_collection(name)
    logger.info("Cleaned all collections in: %s", TEST_DB_NAME)
