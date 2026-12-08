"""Notification service.

Phase 1 ships a no-op stub with the final public signature so that callers
(doctor verification, assignment creation, plan and session events) can emit
events from the moment they exist. Phase 6 replaces the body with the real
implementation (persistence, REST, WebSocket) without touching callers.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import NotificationSeverity, NotificationType


async def notify(
    db: AsyncSession,
    *,
    user_id: Any,
    type: NotificationType,
    title: str,
    body: str,
    severity: NotificationSeverity = NotificationSeverity.INFO,
    data: dict[str, Any] | None = None,
) -> None:
    """Persist a notification for ``user_id``. No-op until Phase 6."""
    return None


async def dispatch(user_id: Any, payload: dict[str, Any]) -> None:
    """Push a notification to connected WebSocket clients. No-op until Phase 6."""
    return None
