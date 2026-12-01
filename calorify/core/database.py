"""
MongoDB connection manager for CalorifyAI.

Provides lazy-initialised database access via ``get_db()``.
Connection parameters are read from the centralised ``Settings`` instance
so that every service talks to the same Atlas cluster.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, PyMongoError

from calorify.core.config import settings
from calorify.core.exceptions import DatabaseError

if TYPE_CHECKING:
    from pymongo.database import Database

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Lazy-initialised MongoDB connection manager.

    The connection is created on the first call to :pymethod:`get_database`
    rather than at import time, which keeps module-level side-effects to zero
    and makes testing straightforward.
    """

    def __init__(self) -> None:
        self._client: MongoClient | None = None
        self._db: Database | None = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_uri() -> tuple[str, str]:
        """Build the Atlas connection URI from settings.

        Returns a ``(uri, db_name)`` tuple.
        """
        if not settings.MONGODB_ATLAS_USER_PASSWORD:
            raise DatabaseError(
                operation="connect",
                message="MONGODB_ATLAS_USER_PASSWORD is not set",
            )

        if not settings.DB_NAME:
            raise DatabaseError(
                operation="connect",
                message="DB_NAME is not set",
            )

        return settings.mongodb_uri, settings.database_name

    def _connect(self) -> None:
        """Establish the MongoDB connection and cache the database handle."""
        uri, db_name = self._build_uri()

        try:
            logger.info("Connecting to MongoDB Atlas (database=%s) ...", db_name)
            self._client = MongoClient(uri)
            self._db = self._client.get_database()
            logger.info("MongoDB connection established (database=%s)", db_name)
        except ConnectionFailure as exc:
            logger.error("MongoDB connection failed: %s", exc)
            raise DatabaseError(
                operation="connect",
                message=f"Failed to connect to MongoDB: {exc}",
            ) from exc
        except PyMongoError as exc:
            logger.error("Unexpected MongoDB error during connection: %s", exc)
            raise DatabaseError(
                operation="connect",
                message=f"Unexpected MongoDB error: {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_database(self) -> Database:
        """Return the ``pymongo.database.Database`` instance.

        Initialises the connection lazily on first access.
        """
        if self._db is None:
            self._connect()
        assert self._db is not None  # noqa: S101 – guaranteed by _connect
        return self._db

    def close(self) -> None:
        """Close the underlying ``MongoClient`` and reset cached handles."""
        if self._client is not None:
            logger.info("Closing MongoDB connection")
            self._client.close()
            self._client = None
            self._db = None


# ---------------------------------------------------------------------------
# Module-level singleton + convenience accessor
# ---------------------------------------------------------------------------

_manager = DatabaseManager()


def get_db() -> Database:
    """Return the shared MongoDB database instance.

    This is the primary entry-point that application code should use::

        from calorify.core.database import get_db

        db = get_db()
        db.users.find_one({"uid": uid})
    """
    return _manager.get_database()
