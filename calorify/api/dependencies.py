"""
FastAPI dependency functions for database access and authentication.

Every authenticated endpoint requires a valid Bearer token (Firebase JWT)
or an admin API key. There is no dev fallback — unauthenticated requests
are rejected with 401.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.database import Database

from calorify.core.database import get_db as _get_shared_db

logger = logging.getLogger(__name__)

# auto_error=False so requests with admin key (no Bearer token) aren't rejected
# before reaching get_current_user. Token presence is enforced manually below.
_bearer_scheme = HTTPBearer(auto_error=False)


def get_db() -> Database:
    """FastAPI dependency that returns the shared MongoDB database instance."""
    return _get_shared_db()


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> dict[str, Any]:
    """FastAPI dependency that returns the authenticated user.

    Authentication is checked in this order:
    1. ``X-Admin-Key`` header — admin impersonation (requires ``X-User-Id``)
    2. Bearer token — Firebase auth (verified)

    Anything else returns 401.
    """
    # --- Admin API key authentication ---
    admin_key = request.headers.get("X-Admin-Key")
    if admin_key:
        from calorify.core.auth import verify_admin_api_key
        from calorify.core.exceptions import AuthenticationError

        try:
            return verify_admin_api_key(admin_key, request.headers.get("X-User-Id"))
        except AuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=exc.message,
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    # --- Bearer token (Firebase JWT) — required ---
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No authorization token provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    from calorify.core.auth import verify_firebase_token

    token = credentials.credentials
    try:
        decoded = verify_firebase_token(token)
        logger.debug("Authenticated user: %s", decoded.get("uid"))
    except Exception as exc:
        logger.warning("Authentication failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    # Check if account is deleted
    _check_account_not_deleted(decoded["uid"])

    return decoded


def _check_account_not_deleted(user_id: str) -> None:
    """Reject requests from soft-deleted accounts."""
    try:
        db = _get_shared_db()
        doc = db["User"].find_one(
            {"user_id": user_id, "is_deleted": True},
            {"_id": 1},
        )
        if doc is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account has been deleted",
            )
    except HTTPException:
        raise
    except Exception:
        # DB failure should not block auth — log and continue
        logger.warning("Failed to check deleted status for %s", user_id, exc_info=True)
