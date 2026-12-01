"""
End-to-end test for the Pattern Discovery pipeline.

Runs the full 5-step pipeline (gather → analyze → dedup → validate → insert)
against a test database with seeded dummy data.

Usage:
    # From the project root (calorify_ai/):
    # 1. Ensure .env has MongoDB creds + OPENAI_API_KEY
    # 2. Run:
    python -m calorify.workers.tests.pattern_discovery.test_pipeline

    # To seed only (inspect data without running pipeline):
    python -m calorify.workers.tests.pattern_discovery.test_pipeline --seed-only

    # To clean up test DB:
    python -m calorify.workers.tests.pattern_discovery.test_pipeline --cleanup-only
"""

from __future__ import annotations

import json
import logging
import os
import sys

# ---------------------------------------------------------------------------
# Override DB settings BEFORE any calorify imports so the pipeline
# talks to the test database, not dev/prod.
# ---------------------------------------------------------------------------
os.environ["DB_NAME"] = "calorify"
os.environ["STAGE"] = "arpit_test"

from calorify.workers.tests.pattern_discovery.conftest import (
    TEST_DB_NAME,
    TEST_USER_ID,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.pattern_discovery.seed import seed_all

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def run_seed(db) -> None:
    """Seed the test database with dummy data."""
    logger.info("Seeding test data for user: %s", TEST_USER_ID)
    counts = seed_all(db, TEST_USER_ID)
    total = sum(counts.values())
    logger.info("Seeded %d total documents across %d collections", total, len(counts))
    for collection, count in sorted(counts.items()):
        if count > 0:
            logger.info("  %s: %d documents", collection, count)


def run_pipeline(db) -> None:
    """Run the pattern discovery pipeline against the test DB."""
    # Monkey-patch get_db to return our test DB
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.workers.pattern_worker import run_pattern_discovery

    logger.info("Running pattern discovery pipeline for user: %s", TEST_USER_ID)
    result = run_pattern_discovery(
        user_id=TEST_USER_ID,
        job_id="test_pattern_discovery_001",
    )

    logger.info("Pipeline result:")
    logger.info(json.dumps(result, indent=2, default=str))

    # Summary
    discovery = result.get("discovery", {})
    logger.info(
        "Summary: %d discovered → %d after dedup → %d after validation → %d inserted",
        discovery.get("patterns_discovered_by_llm", 0),
        discovery.get("after_deduplication", 0),
        discovery.get("after_validation", 0),
        discovery.get("patterns_inserted", 0),
    )

    # Show inserted patterns
    for p in result.get("inserted_patterns", []):
        logger.info(
            "  Inserted: [%s] %s (id: %s)",
            p.get("pattern_type"),
            p.get("pattern_name"),
            p.get("pattern_id"),
        )


def run_cleanup(client) -> None:
    """Drop the test database."""
    drop_test_db(client)
    logger.info("Test database dropped.")


def main() -> None:
    """Main entry point."""
    args = sys.argv[1:]

    client, db = get_test_db()

    try:
        if "--cleanup-only" in args:
            run_cleanup(client)
            return

        if "--seed-only" in args:
            cleanup_test_collections(db)
            run_seed(db)
            logger.info("Seed complete. DB preserved for inspection: %s", TEST_DB_NAME)
            return

        # Full run: clean → seed → pipeline → report
        cleanup_test_collections(db)
        run_seed(db)
        run_pipeline(db)

        # Ask before cleanup
        logger.info("Test DB preserved: %s. Run with --cleanup-only to drop.", TEST_DB_NAME)

    finally:
        client.close()


if __name__ == "__main__":
    main()
