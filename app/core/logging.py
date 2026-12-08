"""structlog configuration and context helpers."""

from __future__ import annotations

import logging
from contextvars import ContextVar

import structlog

from app.core.config import Settings

_request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
_user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
_role_var: ContextVar[str | None] = ContextVar("role", default=None)


def _context_processor(_logger: object, _method: str, event_dict: dict) -> dict:
    """Inject bound request/user context into every log record."""
    for key, var in (
        ("request_id", _request_id_var),
        ("user_id", _user_id_var),
        ("role", _role_var),
    ):
        value = var.get()
        if value is not None:
            event_dict.setdefault(key, value)
    return event_dict


def bind_request_context(
    *,
    request_id: str | None = None,
    user_id: str | None = None,
    role: str | None = None,
) -> None:
    """Bind correlation fields for the current request context."""
    if request_id is not None:
        _request_id_var.set(request_id)
    if user_id is not None:
        _user_id_var.set(user_id)
    if role is not None:
        _role_var.set(role)


def reset_request_context() -> None:
    """Clear the per-request logging context."""
    _request_id_var.set(None)
    _user_id_var.set(None)
    _role_var.set(None)


def configure_logging(settings: Settings) -> None:
    """Configure structlog for console or JSON output."""
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=level)

    processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _context_processor,
    ]
    if settings.LOG_FORMAT == "json":
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)
