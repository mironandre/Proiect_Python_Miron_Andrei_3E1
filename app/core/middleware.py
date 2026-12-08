"""Request-id, access-log and body-size-limit middleware."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from app.core.logging import bind_request_context, get_logger, reset_request_context

_REQUEST_ID_HEADER = "X-Request-ID"
_logger = get_logger("http")


def _is_valid_request_id(value: str) -> bool:
    """Accept an inbound request id only when it is a well-formed UUID."""
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return True


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Accept a valid inbound ``X-Request-ID`` or generate one; echo it back."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        inbound = request.headers.get(_REQUEST_ID_HEADER, "")
        request_id = inbound if _is_valid_request_id(inbound) else str(uuid.uuid4())
        request.state.request_id = request_id
        bind_request_context(request_id=request_id)
        try:
            response = await call_next(request)
        finally:
            reset_request_context()
        response.headers[_REQUEST_ID_HEADER] = request_id
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Emit exactly one ``http.request`` log line per request."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        _logger.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
            request_id=getattr(request.state, "request_id", None),
        )
        return response


class BodySizeLimitMiddleware:
    """Reject bodies larger than ``max_body_bytes`` with a 413 envelope.

    Checks the ``Content-Length`` header first, then counts streamed bytes to
    catch chunked uploads that omit or understate the header.
    """

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v for k, v in scope.get("headers", [])}
        content_length = headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_body_bytes:
                    await self._reject(scope, send)
                    return
            except ValueError:
                pass

        total = 0
        limit = self.max_body_bytes
        state = {"rejected": False}

        async def limited_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    state["rejected"] = True
                    # Signal end of stream; the wrapped send is a no-op once
                    # rejected, so the downstream app cannot emit a response.
                    return {"type": "http.request", "body": b"", "more_body": False}
            return message

        async def guarded_send(message) -> None:
            if state["rejected"]:
                return
            await send(message)

        await self.app(scope, limited_receive, guarded_send)

        if state["rejected"]:
            await self._reject(scope, send)

    async def _reject(self, scope, send) -> None:
        request_id = None
        headers = {k.decode("latin-1").lower(): v for k, v in scope.get("headers", [])}
        inbound = headers.get("x-request-id")
        if inbound is not None:
            candidate = inbound.decode("latin-1")
            if _is_valid_request_id(candidate):
                request_id = candidate
        if request_id is None:
            request_id = str(uuid.uuid4())

        timestamp = (
            datetime.now(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        response = JSONResponse(
            status_code=413,
            content={
                "error_code": "PAYLOAD_TOO_LARGE",
                "message": "Request body is too large.",
                "details": None,
                "timestamp": timestamp,
                "request_id": request_id,
            },
            headers={_REQUEST_ID_HEADER: request_id},
        )
        await response(scope, self._empty_receive, send)

    @staticmethod
    async def _empty_receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}


__all__ = [
    "AccessLogMiddleware",
    "BodySizeLimitMiddleware",
    "RequestIdMiddleware",
    "Response",
]
