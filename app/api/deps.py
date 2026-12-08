"""Shared FastAPI dependencies: db, current user, role guards, pagination."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    AccountDisabledError,
    DoctorNotVerifiedError,
    ForbiddenError,
    InvalidTokenError,
    UnauthorizedError,
)
from app.core.logging import bind_request_context
from app.core.security import decode_token
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User


def _extract_bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError("Not authenticated.")
    return token


async def get_current_user(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """Decode the access token, reload the user and reject inactive accounts."""
    token = _extract_bearer_token(request)
    payload = decode_token(token, expected_type="access")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise InvalidTokenError("The token is invalid.") from exc

    user = await db.get(User, user_id)
    if user is None:
        raise InvalidTokenError("The token is invalid.")
    if not user.is_active:
        raise AccountDisabledError("This account is disabled.")

    bind_request_context(user_id=str(user.id), role=user.role.value)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole):
    """Return a dependency that allows only the given roles."""

    async def _guard(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ForbiddenError("You do not have access to this resource.")
        return user

    return _guard


async def require_verified_doctor(user: CurrentUser) -> User:
    """Allow only verified doctors (used for clinical endpoints)."""
    if user.role != UserRole.DOCTOR:
        raise ForbiddenError("You do not have access to this resource.")
    if not user.is_verified:
        raise DoctorNotVerifiedError("Your doctor account is not verified.")
    return user


class PaginationParams:
    """Standard ``limit`` / ``offset`` pagination query parameters (§1.7)."""

    def __init__(
        self,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> None:
        self.limit = limit
        self.offset = offset


Pagination = Annotated[PaginationParams, Depends(PaginationParams)]
DbSession = Annotated[AsyncSession, Depends(get_db)]
