"""Test configuration for Onboarding tests."""

from __future__ import annotations

import logging
import os

from pymongo import MongoClient
from pymongo.database import Database

logger = logging.getLogger(__name__)

TEST_DB_NAME = "calorify_arpit_test"


def get_test_db() -> tuple[MongoClient, Database]:
    password = os.environ.get("MONGODB_ATLAS_USER_PASSWORD", "")
    host = os.environ.get("MONGODB_CLUSTER_HOST", "")
    user = os.environ.get("MONGODB_CLUSTER_USER", "")

    if not password:
        raise RuntimeError("Missing MONGODB_ATLAS_USER_PASSWORD env var.")

    uri = f"mongodb+srv://{user}:{password}@{host}/{TEST_DB_NAME}?retryWrites=true&w=majority"
    client = MongoClient(uri)
    db = client[TEST_DB_NAME]
    logger.info("Connected to test database: %s", TEST_DB_NAME)
    return client, db


def cleanup_test_collections(db: Database) -> None:
    for name in db.list_collection_names():
        db.drop_collection(name)
    logger.info("Cleaned all collections in: %s", TEST_DB_NAME)
