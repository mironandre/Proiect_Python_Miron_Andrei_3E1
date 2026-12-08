"""Shared Pydantic contracts: pagination and the error envelope."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """A paginated response body."""

    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorEnvelope(BaseModel):
    """The standard error response body (§5.0.1)."""

    error_code: str
    message: str
    details: Any | None = None
    timestamp: datetime
    request_id: str | None = None
