"""Authentication and token-management routes (A1-A8)."""

from __future__ import annotations

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    TokenValidation,
    UserRead,
)
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: DbSession) -> UserRead:
    user = await auth_service.register(db, payload)
    return UserRead.model_validate(user)


@router.post("/login", response_model=TokenPair)
async def login(payload: LoginRequest, db: DbSession) -> TokenPair:
    tokens = await auth_service.login(db, payload.email, payload.password)
    return TokenPair.model_validate(tokens)


@router.post("/token", response_model=TokenPair)
async def token(
    db: DbSession,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> TokenPair:
    tokens = await auth_service.login(db, form_data.username, form_data.password)
    return TokenPair.model_validate(tokens)


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest, db: DbSession) -> TokenPair:
    tokens = await auth_service.refresh(db, payload.refresh_token)
    return TokenPair.model_validate(tokens)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(payload: RefreshRequest, db: DbSession, _user: CurrentUser) -> None:
    await auth_service.logout(db, payload.refresh_token)


@router.get("/validate", response_model=TokenValidation)
async def validate(request: Request, user: CurrentUser) -> TokenValidation:
    # If get_current_user succeeded the access token is valid; read its exp.
    from datetime import datetime

    from app.core.security import decode_token

    header = request.headers.get("Authorization", "")
    _, _, raw = header.partition(" ")
    payload = decode_token(raw, expected_type="access")
    expires_at = datetime.fromtimestamp(payload["exp"], tz=UTC)
    return TokenValidation(
        valid=True,
        user_id=user.id,
        role=user.role,
        expires_at=expires_at,
    )


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordRequest, db: DbSession, user: CurrentUser
) -> None:
    await auth_service.change_password(
        db, user, payload.current_password, payload.new_password
    )
