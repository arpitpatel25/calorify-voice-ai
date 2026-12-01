"""
Firebase authentication provider for CalorifyAI.

Wraps the ``firebase_admin`` SDK with lazy initialisation, automatic
reinitialization on transient failures, and structured error handling via
:class:`~calorify.core.exceptions.AuthenticationError`.

Firebase service-account credentials are fetched from AWS Secrets Manager.
All configuration is sourced from the centralised ``Settings`` instance.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import boto3
import firebase_admin
from firebase_admin import auth, credentials

from calorify.core.config import settings
from calorify.core.exceptions import AuthenticationError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Credentials helper
# ---------------------------------------------------------------------------


def _get_firebase_credentials() -> dict[str, Any]:
    """Fetch Firebase service-account credentials from AWS Secrets Manager.

    Handles the common case where the secret value is either:
    * A direct Firebase service-account JSON object, or
    * A JSON object with a nested stringified credential under a well-known key.
    """
    secret_name = settings.FIREBASE_SECRET_NAME
    region = settings.MY_AWS_REGION

    session = boto3.session.Session()
    client = session.client("secretsmanager", region_name=region)

    secret_response = client.get_secret_value(SecretId=secret_name)
    secret_string = secret_response.get("SecretString")
    if not secret_string:
        raise AuthenticationError(
            message=f"Secrets Manager returned no SecretString for: {secret_name}",
        )

    try:
        top_obj = json.loads(secret_string)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse secret string as JSON: %s", exc)
        raise AuthenticationError(
            message="Firebase secret is not valid JSON",
        ) from exc

    firebase_creds = _extract_firebase_dict(top_obj)

    # Fix escaped newlines in private key (common Secrets Manager artifact)
    private_key = firebase_creds.get("private_key", "")
    if isinstance(private_key, str) and "\\n" in private_key:
        firebase_creds["private_key"] = private_key.replace("\\n", "\n")

    return firebase_creds


def _looks_like_firebase_dict(obj: Any) -> bool:
    """Return ``True`` if *obj* looks like a Firebase service-account dict."""
    return isinstance(obj, dict) and bool(
        {"private_key", "project_id", "client_email"} & obj.keys()
    )


def _extract_firebase_dict(top_obj: Any) -> dict[str, Any]:
    """Locate the Firebase credentials dict inside *top_obj*."""
    if _looks_like_firebase_dict(top_obj):
        return top_obj

    # Try well-known nested key names
    nested_key_candidates = [
        "firebase_credentials_calorifyai",
        "firebase_credentials",
        "firebase",
        "service_account",
        "serviceAccount",
    ]

    if isinstance(top_obj, dict):
        for key in nested_key_candidates:
            value = top_obj.get(key)
            if isinstance(value, str):
                try:
                    parsed = json.loads(value)
                    if _looks_like_firebase_dict(parsed):
                        return parsed
                except json.JSONDecodeError:
                    logger.debug("Nested key '%s' is not valid JSON", key)

        # Fallback: any string value that parses to a Firebase-like dict
        for key, value in top_obj.items():
            if isinstance(value, str) and value.strip().startswith("{") and "private_key" in value:
                try:
                    parsed = json.loads(value)
                    if _looks_like_firebase_dict(parsed):
                        return parsed
                except json.JSONDecodeError:
                    continue

    logger.error(
        "Could not find Firebase credentials in secret; top-level keys: %s",
        list(top_obj.keys()) if isinstance(top_obj, dict) else None,
    )
    raise AuthenticationError(
        message="Firebase credentials not found in Secrets Manager secret",
    )


# ---------------------------------------------------------------------------
# Auth provider
# ---------------------------------------------------------------------------


class FirebaseAuthProvider:
    """Manages Firebase Admin SDK initialisation and token verification.

    Supports automatic reinitialization when verification fails due to
    transient SDK state issues (observed in long-running Lambda containers).
    """

    def __init__(self) -> None:
        self._initialized: bool = False

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        """Initialise the Firebase Admin SDK if not already initialised."""
        if firebase_admin._apps:
            self._initialized = True
            return

        try:
            logger.info("Initialising Firebase Admin SDK")
            cred = credentials.Certificate(_get_firebase_credentials())
            firebase_admin.initialize_app(cred)
            self._initialized = True
            logger.info("Firebase Admin SDK initialised successfully")
        except AuthenticationError:
            raise
        except Exception as exc:
            logger.error("Failed to initialise Firebase Admin SDK: %s", exc)
            raise AuthenticationError(
                message=f"Firebase initialisation failed: {exc}",
            ) from exc

    def _reinitialize(self) -> None:
        """Force-reinitialise the Firebase Admin SDK.

        Clears the internal app registry and creates a fresh app instance.
        """
        logger.warning("Reinitialising Firebase Admin SDK")
        firebase_admin._apps.clear()
        self._initialized = False
        self.initialize()

    # ------------------------------------------------------------------
    # Token verification
    # ------------------------------------------------------------------

    def verify_token(self, token: str) -> dict[str, Any]:
        """Verify a Firebase ID token and return the decoded claims.

        On the first failure the SDK is reinitialised and verification is
        retried once.  If the second attempt also fails an
        :class:`AuthenticationError` is raised.

        Parameters
        ----------
        token:
            Raw Firebase ID token (JWT string).

        Returns
        -------
        dict:
            Decoded token payload (contains ``uid``, ``email``, etc.).
        """
        if not self._initialized:
            self.initialize()

        try:
            return auth.verify_id_token(token)
        except Exception as first_exc:
            logger.warning(
                "Firebase token verification failed, attempting reinitialization: %s",
                first_exc,
            )

        # Retry after reinitialising
        try:
            self._reinitialize()
            decoded = auth.verify_id_token(token)
            logger.info("Firebase token verification succeeded after reinitialization")
            return decoded
        except Exception as second_exc:
            logger.error("Token verification failed after reinitialization: %s", second_exc)
            raise AuthenticationError(
                message="Invalid or expired Firebase token",
                details={"reason": str(second_exc)},
            ) from second_exc


# ---------------------------------------------------------------------------
# Admin API key authentication
# ---------------------------------------------------------------------------


def verify_admin_api_key(api_key: str, user_id: str | None) -> dict[str, Any]:
    """Verify an admin API key and return a user-like dict for the given *user_id*.

    Raises
    ------
    AuthenticationError
        If the admin key feature is not configured or the key is invalid.
    ValueError
        If *user_id* is not provided.
    """
    if not settings.ADMIN_API_KEY:
        raise AuthenticationError(
            message="Admin API key authentication is not configured",
        )
    if api_key != settings.ADMIN_API_KEY:
        raise AuthenticationError(
            message="Invalid admin API key",
        )
    if not user_id:
        raise ValueError("X-User-Id header is required when using admin API key")

    logger.info("Admin API key auth — acting as user: %s", user_id)
    return {"uid": user_id}


# ---------------------------------------------------------------------------
# Module-level singleton + convenience accessor
# ---------------------------------------------------------------------------

firebase_auth = FirebaseAuthProvider()


def verify_firebase_token(token: str) -> dict[str, Any]:
    """Verify a Firebase ID token using the shared provider.

    Convenience wrapper around ``firebase_auth.verify_token``::

        from calorify.core.auth import verify_firebase_token

        claims = verify_firebase_token(raw_token)
        uid = claims["uid"]
    """
    return firebase_auth.verify_token(token)
