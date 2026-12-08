"""Application error hierarchy and exception handlers producing the §5.0.1 envelope."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings


class AppError(Exception):
    """Base application error mapped to the standard JSON envelope."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any = None,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        self.message = message or self.__class__.__name__
        self.details = details
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        super().__init__(self.message)


class NotFoundError(AppError):
    status_code = 404
    error_code = "NOT_FOUND"


class ForbiddenError(AppError):
    status_code = 403
    error_code = "FORBIDDEN"


class ConflictError(AppError):
    status_code = 409
    error_code = "CONFLICT"


class UnauthorizedError(AppError):
    status_code = 401
    error_code = "NOT_AUTHENTICATED"


class InvalidCredentialsError(UnauthorizedError):
    error_code = "INVALID_CREDENTIALS"


class InvalidTokenError(UnauthorizedError):
    error_code = "INVALID_TOKEN"


class TokenExpiredError(UnauthorizedError):
    error_code = "TOKEN_EXPIRED"


class AccountDisabledError(ForbiddenError):
    error_code = "ACCOUNT_DISABLED"


class DoctorNotVerifiedError(ForbiddenError):
    error_code = "DOCTOR_NOT_VERIFIED"


class ValidationAppError(AppError):
    status_code = 422
    error_code = "VALIDATION_ERROR"


class PayloadTooLargeError(AppError):
    status_code = 413
    error_code = "PAYLOAD_TOO_LARGE"


class WrongPasswordError(AppError):
    status_code = 400
    error_code = "WRONG_PASSWORD"


def _now_iso() -> str:
    return (
        datetime.now(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _envelope(
    *,
    error_code: str,
    message: str,
    details: Any,
    request_id: str | None,
) -> dict[str, Any]:
    return {
        "error_code": error_code,
        "message": message,
        "details": details,
        "timestamp": _now_iso(),
        "request_id": request_id,
    }


# HTTP status code -> canonical error_code for framework-raised HTTP errors.
_HTTP_STATUS_CODE_MAP = {
    401: "NOT_AUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
}


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Render an :class:`AppError` as the standard envelope."""
    return JSONResponse(
        status_code=exc.status_code,
        content=_envelope(
            error_code=exc.error_code,
            message=exc.message,
            details=exc.details,
            request_id=_request_id(request),
        ),
    )


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Render FastAPI request-validation errors as the standard envelope."""
    details = [
        {"loc": list(err.get("loc", [])), "msg": err.get("msg"), "type": err.get("type")}
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=_envelope(
            error_code="VALIDATION_ERROR",
            message="Request validation failed.",
            details=details,
            request_id=_request_id(request),
        ),
    )


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Render Starlette/FastAPI HTTP exceptions as the standard envelope."""
    error_code = _HTTP_STATUS_CODE_MAP.get(exc.status_code, "INTERNAL_ERROR")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    headers = getattr(exc, "headers", None)
    return JSONResponse(
        status_code=exc.status_code,
        content=_envelope(
            error_code=error_code,
            message=message,
            details=None,
            request_id=_request_id(request),
        ),
        headers=headers,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render any unhandled exception as a generic 500 envelope."""
    settings = get_settings()
    details = None
    if settings.DEBUG and settings.ENVIRONMENT != "production":
        details = {"type": type(exc).__name__, "message": str(exc)}
    return JSONResponse(
        status_code=500,
        content=_envelope(
            error_code="INTERNAL_ERROR",
            message="Internal server error.",
            details=details,
            request_id=_request_id(request),
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register every exception handler on the application."""
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
