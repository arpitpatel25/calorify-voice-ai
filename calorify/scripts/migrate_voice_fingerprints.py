"""
Migrate legacy voice-embedding fields into per-device fingerprints.

Reads every User document with embeddings stored in the legacy
``voice_embedding(s)`` fields but no entries in ``voice_fingerprints``.
For each one, creates a single fingerprint with
``device_key="default"`` and ``device_label="Default"``, sets it as the
user's ``default_fingerprint_id``, and leaves the legacy fields in
place — readers still fall back to them for any user that somehow
slips past this script, and the new gate refreshes the mirror on
every write.

Idempotent — running it a second time finds nothing to migrate and
exits cleanly. Safe to run on prod and dev with the same code.

Usage:
    STAGE=dev venv/bin/python -m calorify.scripts.migrate_voice_fingerprints
    STAGE=prod venv/bin/python -m calorify.scripts.migrate_voice_fingerprints
"""

from __future__ import annotations

import logging
import os
import sys
import uuid
from datetime import datetime, timezone

# Ensure the project root is on the path when invoked as a script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(".env.dev")
os.environ.setdefault("STAGE", "dev")

from calorify.core.database import get_db  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def migrate() -> tuple[int, int]:
    """Run the migration once.

    Returns (migrated, skipped) — number of users updated and number
    that already had fingerprints (or no enrollment at all).
    """
    db = get_db()
    collection = db["User"]

    cursor = collection.find(
        {
            "$or": [
                {"voice_embeddings": {"$exists": True, "$ne": None}},
                {"voice_embedding": {"$exists": True, "$ne": None}},
            ],
        },
        {
            "user_id": 1,
            "voice_embeddings": 1,
            "voice_embedding": 1,
            "voice_embedding_threshold": 1,
            "voice_enrolled_at": 1,
            "voice_fingerprints": 1,
            "default_fingerprint_id": 1,
        },
    )

    migrated = 0
    skipped = 0
    for doc in cursor:
        user_id = doc.get("user_id")
        if not user_id:
            continue

        if doc.get("voice_fingerprints"):
            skipped += 1
            continue

        topk = doc.get("voice_embeddings") or []
        single = doc.get("voice_embedding")
        if not topk and single:
            topk = [single]
        if not topk:
            skipped += 1
            continue

        threshold = float(doc.get("voice_embedding_threshold") or 0.3)
        enrolled_at = doc.get("voice_enrolled_at") or datetime.now(timezone.utc)

        fp_id = uuid.uuid4().hex
        fingerprint = {
            "id": fp_id,
            "device_key": "default",
            "device_label": "Default",
            "embeddings": topk,
            "threshold": threshold,
            "enrolled_at": enrolled_at,
        }

        result = collection.update_one(
            {
                "user_id": user_id,
                # Belt-and-braces: don't overwrite if someone enrolled a
                # device while this loop was running.
                "voice_fingerprints": {"$in": [None, []]},
            },
            {
                "$set": {
                    "voice_fingerprints": [fingerprint],
                    "default_fingerprint_id": fp_id,
                    "updated_at": datetime.now(timezone.utc),
                },
            },
        )
        if result.modified_count:
            migrated += 1
            logger.info(
                "Migrated user=%s fingerprint=%s embeddings=%d",
                user_id, fp_id, len(topk),
            )
        else:
            skipped += 1

    return migrated, skipped


if __name__ == "__main__":
    migrated, skipped = migrate()
    logger.info(
        "Migration complete: migrated=%d skipped=%d",
        migrated, skipped,
    )
