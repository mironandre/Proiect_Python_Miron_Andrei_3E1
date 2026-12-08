"""Liveness and readiness endpoints (§5.7), mounted at the root."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import __version__
from app.api.deps import DbSession

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    """Liveness probe."""
    return {"status": "ok", "version": __version__}


@router.get("/health/ready")
async def health_ready(db: DbSession) -> JSONResponse:
    """Readiness probe: verifies database connectivity."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        timestamp = (
            datetime.now(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "database": "error",
                "error_code": "INTERNAL_ERROR",
                "message": "The database is unavailable.",
                "details": None,
                "timestamp": timestamp,
                "request_id": None,
            },
        )
    return JSONResponse(
        status_code=200, content={"status": "ready", "database": "ok"}
    )
