"""FastAPI application factory, lifespan hooks, middleware, and exception handlers."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import (
    analytics,
    auth,
    chat,
    conversations,
    customers,
    events,
    feedback,
    health,
    intelligence,
    intelligence_platform,
    resolution_dna,
    settings as settings_routes,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import RecallDeskError
from app.core.logging import (
    configure_logging,
    get_logger,
    redact_secrets,
    request_id_var,
)
from app.database.connection import get_db
from app.memory.memory import aclose_shared_memory_client
from app.services.seed_service import seed_initial_accounts

logger = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging()

    if settings.jwt_secret_is_ephemeral:
        logger.warning(
            "JWT_SECRET_KEY not set in environment; "
            "generated ephemeral secret for this session"
        )

    db = get_db()
    db.run_migrations()
    seed_initial_accounts(db)

    logger.info(
        "RecallDesk backend initialized",
        extra={"extra_fields": {"environment": settings.environment}},
    )

    try:
        yield
    finally:
        await aclose_shared_memory_client()
        logger.info("RecallDesk backend shut down cleanly")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    app = FastAPI(
        title="RecallDesk API",
        description=(
            "Persistent-Memory AI Customer Support Platform "
            "powered by Hindsight and Groq."
        ),
        version=cfg.app_version,
        lifespan=lifespan,
    )

    # CORS configuration: allow the deployed Vercel frontend.
    allowed_origins = list(cfg.cors_origins)

    vercel_origin = "https://recall-desk-liard.vercel.app"

    if vercel_origin not in allowed_origins:
        allowed_origins.append(vercel_origin)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=[
            "GET",
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
            "OPTIONS",
        ],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
        ],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(req_id)

        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            request_id_var.reset(token)

    @app.exception_handler(RecallDeskError)
    async def recalldesk_exception_handler(
        request: Request,
        exc: RecallDeskError,
    ):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.error_code,
                "detail": redact_secrets(exc.message),
                "request_id": request_id_var.get("-"),
            },
        )

    @app.exception_handler(sqlite3.Error)
    async def database_exception_handler(
        request: Request,
        exc: sqlite3.Error,
    ):
        logger.error("Database service unavailable", exc_info=exc)

        return JSONResponse(
            status_code=503,
            content={
                "error": "database_unavailable",
                "detail": (
                    "Database service is temporarily unavailable. "
                    "Please try again shortly."
                ),
                "request_id": request_id_var.get("-"),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ):
        logger.error("Unhandled server exception", exc_info=exc)

        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_server_error",
                "detail": (
                    "An unexpected error occurred. Please try again later."
                ),
                "request_id": request_id_var.get("-"),
            },
        )

    # Register API routes
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(feedback.router)
    app.include_router(conversations.router)
    app.include_router(customers.router)
    app.include_router(analytics.router)
    app.include_router(intelligence.router)
    app.include_router(resolution_dna.router)
    app.include_router(events.router)
    app.include_router(intelligence_platform.router)
    app.include_router(settings_routes.router)

    return app


app = create_app()