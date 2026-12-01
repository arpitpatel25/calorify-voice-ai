"""
FastAPI exception handlers for the CalorifyError hierarchy.

Maps each CalorifyError subclass to the appropriate HTTP status code and
provides a catch-all for unhandled exceptions.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from calorify.core.exceptions import CalorifyError

logger = logging.getLogger(__name__)


def _calorify_error_handler(request: Request, exc: CalorifyError) -> JSONResponse:
    """Handle any CalorifyError by mapping its status_code to an HTTP response."""
    logger.warning(
        "CalorifyError [%s] %d: %s",
        type(exc).__name__,
        exc.status_code,
        exc.message,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_dict(),
    )


def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all for exceptions not in the CalorifyError hierarchy."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "error": "InternalServerError",
            "message": "An unexpected error occurred",
        },
    )


def register_error_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the FastAPI application."""
    app.add_exception_handler(CalorifyError, _calorify_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
