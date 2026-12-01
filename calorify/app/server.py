"""
FastAPI application factory and module-level app instance.

Creates the app, registers error handlers, imports modules (triggering
their registration with the registry), and mounts auto-generated CRUD routers.
"""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from calorify.api.error_handlers import register_error_handlers
from calorify.api.router_factory import create_module_routers
from calorify.api.routes.routines import router as routines_router
from calorify.app.menstrual_cycle.routes import router as menstrual_cycle_router
from calorify.app.nutrition.routes import router as nutrition_router
from calorify.app.patterns.routes import router as patterns_router
from calorify.app.protein.routes import router as protein_router
from calorify.app.recovery_engine.routes import router as recovery_router
from calorify.app.sleep.routes import router as sleep_router
from calorify.app.training.routes import (
    analytics_router as training_analytics_router,
    router as training_router,
)
from calorify.app.conversation.routes import router as conversation_router
from calorify.app.user.routes import router as user_router
from calorify.core.registry import registry

logger = logging.getLogger(__name__)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log every HTTP request with method, path, status, duration, and
    correlation id (from X-Request-Id header if present).

    Output format:
        [HTTP] POST /v2/nutrition/analyze → 202 in 1842ms (req_id=abc123)
        [HTTP] POST /v2/sleep/log → 400 in 42ms (req_id=def456) error: "Invalid data"

    The X-Request-Id header is sent by the Flutter client so we can
    correlate a single request across Flutter logs and backend logs by
    grepping the same id in both places.
    """

    async def dispatch(self, request: Request, call_next):
        start_ns = time.perf_counter_ns()
        request_id = request.headers.get("X-Request-Id", "-")
        method = request.method
        path = request.url.path

        # Entry log (short — just method + path + id). Useful to see
        # which requests arrived even if something blows up mid-handler.
        logger.info("[HTTP] ENTRY %s %s req_id=%s", method, path, request_id)

        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000
            logger.exception(
                "[HTTP] %s %s → 500 in %.0fms req_id=%s EXCEPTION: %s",
                method,
                path,
                elapsed_ms,
                request_id,
                exc,
            )
            raise

        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000
        status = response.status_code

        # Echo the request id back to the client so they know we saw it.
        response.headers["X-Request-Id"] = request_id

        if status >= 400:
            logger.warning(
                "[HTTP] %s %s → %d in %.0fms req_id=%s (client/server error)",
                method,
                path,
                status,
                elapsed_ms,
                request_id,
            )
        else:
            logger.info(
                "[HTTP] %s %s → %d in %.0fms req_id=%s",
                method,
                path,
                status,
                elapsed_ms,
                request_id,
            )

        return response


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    app = FastAPI(
        title="CalorifyAI",
        description="Modular health-tracking backend",
        version="2.0.0",
    )

    # --- Request logging middleware ---
    # Registered first so it sees every request regardless of routing.
    app.add_middleware(RequestLoggingMiddleware)

    # --- Exception handlers ---
    register_error_handlers(app)

    # --- Import modules (triggers registry.register() in each __init__.py) ---
    # Canonical list lives in calorify.app._module_imports so Lambda workers
    # can share the same registration side-effects. Never remove this line —
    # without it, registry.get_all() would be empty and auto-CRUD mounting
    # below would silently no-op.
    import calorify.app._module_imports  # noqa: F401

    logger.info(
        "Registered %d module(s): %s",
        len(registry.get_all()),
        [m.name.value for m in registry.get_all()],
    )

    # --- Auto-generate and mount CRUD routers ---
    for prefix, router in create_module_routers(registry):
        app.include_router(router, prefix=f"/v2{prefix}", tags=[prefix.split("/")[-1]])

    # --- Health endpoint (used by EC2 reverse proxy + uptime checks) ---
    @app.get("/health", tags=["health"])
    def health() -> dict:
        return {"status": "ok"}

    # --- Custom (non-event) routers ---
    app.include_router(routines_router, prefix="/v2/routines", tags=["routines"])
    app.include_router(nutrition_router)  # /v2/nutrition
    app.include_router(protein_router)  # /v2/protein
    app.include_router(sleep_router)  # /v2/sleep
    app.include_router(training_router)  # /v2/workouts
    app.include_router(training_analytics_router)  # /v2/training/analytics
    app.include_router(recovery_router)  # /v2/recovery
    app.include_router(patterns_router)  # /v2/patterns
    app.include_router(menstrual_cycle_router)  # /v2/menstrual-cycle
    app.include_router(user_router)  # /v2/users
    app.include_router(conversation_router)  # /v2/conversations, /v2/users/me/latest-summary

    return app


app = create_app()
