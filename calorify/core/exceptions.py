"""
Custom exception hierarchy for CalorifyAI.

Every exception carries a machine-readable `status_code` (maps to HTTP)
and an optional `details` dict for structured error context.
"""

from __future__ import annotations

from typing import Any


class CalorifyError(Exception):
    """Base exception for all CalorifyAI errors."""

    status_code: int = 500

    def __init__(
        self,
        message: str = "An unexpected error occurred",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.details = details or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        """Serialise for HTTP error responses."""
        payload: dict[str, Any] = {
            "error": type(self).__name__,
            "message": self.message,
        }
        if self.details:
            payload["details"] = self.details
        return payload


# ---------------------------------------------------------------------------
# Client errors (4xx)
# ---------------------------------------------------------------------------


class ValidationError(CalorifyError):
    """Invalid input data."""

    status_code: int = 400

    def __init__(
        self,
        message: str = "Validation failed",
        errors: list[str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        details = details or {}
        if errors:
            details["errors"] = errors
        super().__init__(message=message, details=details)
        self.errors = errors or []


class NotFoundError(CalorifyError):
    """Requested entity does not exist."""

    status_code: int = 404

    def __init__(
        self,
        entity: str = "Entity",
        entity_id: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        message = f"{entity} not found"
        if entity_id:
            message = f"{entity} with id '{entity_id}' not found"
        super().__init__(message=message, details=details)
        self.entity = entity
        self.entity_id = entity_id


class DuplicateError(CalorifyError):
    """Entity already exists (unique constraint violation)."""

    status_code: int = 409

    def __init__(
        self,
        entity: str = "Entity",
        identifier: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        message = f"{entity} already exists"
        if identifier:
            message = f"{entity} '{identifier}' already exists"
        super().__init__(message=message, details=details)
        self.entity = entity
        self.identifier = identifier


class AuthenticationError(CalorifyError):
    """Authentication failure (invalid or missing credentials)."""

    status_code: int = 401

    def __init__(
        self,
        message: str = "Authentication failed",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message=message, details=details)


class AuthorizationError(CalorifyError):
    """Authorisation failure (valid credentials but insufficient permissions)."""

    status_code: int = 403

    def __init__(
        self,
        message: str = "Permission denied",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# External service errors (5xx)
# ---------------------------------------------------------------------------


class ExternalServiceError(CalorifyError):
    """Failure in an external dependency (DB, queue, LLM, etc.)."""

    status_code: int = 502

    def __init__(
        self,
        service: str = "external service",
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        full_message = message or f"{service} request failed"
        super().__init__(message=full_message, details=details)
        self.service = service


class DatabaseError(ExternalServiceError):
    """MongoDB-specific failure."""

    def __init__(
        self,
        operation: str = "unknown",
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        full_message = message or f"Database operation '{operation}' failed"
        super().__init__(service="MongoDB", message=full_message, details=details)
        self.operation = operation


class QueueError(ExternalServiceError):
    """SQS-specific failure."""

    def __init__(
        self,
        operation: str = "unknown",
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        full_message = message or f"Queue operation '{operation}' failed"
        super().__init__(service="SQS", message=full_message, details=details)
        self.operation = operation
