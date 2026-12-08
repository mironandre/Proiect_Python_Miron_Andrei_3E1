"""Application factory: logging, middleware, routers and exception handlers."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1 import health
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    AccessLogMiddleware,
    BodySizeLimitMiddleware,
    RequestIdMiddleware,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure the trace storage directory exists on startup."""
    settings = get_settings()
    os.makedirs(settings.TRACE_STORAGE_DIR, exist_ok=True)
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.APP_NAME,
        version=__version__,
        lifespan=lifespan,
    )

    # Middleware. Starlette runs middleware in reverse registration order, so
    # the last added wraps the request first. Desired inbound order is:
    # body-size limit -> request-id -> access log -> CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        BodySizeLimitMiddleware, max_body_bytes=settings.MAX_BODY_BYTES
    )

    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    app.include_router(health.router)

    return app


app = create_app()
