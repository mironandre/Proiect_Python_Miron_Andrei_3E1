"""Authentication use-cases: registration, login, refresh rotation, logout."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import (
    AccountDisabledError,
    ConflictError,
    InvalidCredentialsError,
    InvalidTokenError,
    TokenExpiredError,
    WrongPasswordError,
)
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    dummy_verify,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.db.base import utcnow
from app.models.enums import UserRole
from app.models.user import RefreshToken, User
from app.schemas.auth import RegisterRequest

logger = get_logger("auth")


def _normalise_email(email: str) -> str:
    return email.strip().lower()


async def _get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def _store_refresh_token(
    db: AsyncSession, user: User, token: str, jti: str, expires_at: datetime
) -> RefreshToken:
    row = RefreshToken(
        user_id=user.id,
        jti=jti,
        token_hash=hash_refresh_token(token),
        expires_at=expires_at,
    )
    db.add(row)
    return row


async def _issue_token_pair(db: AsyncSession, user: User) -> dict:
    settings = get_settings()
    role = user.role.value
    subject = str(user.id)
    access_token, _, _ = create_access_token(subject, role)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(subject, role)
    await _store_refresh_token(db, user, refresh_token, refresh_jti, refresh_exp)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": user,
    }


async def _revoke_all_refresh_tokens(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def register(db: AsyncSession, payload: RegisterRequest) -> User:
    """Register a new patient or doctor. Doctors start unverified."""
    email = _normalise_email(payload.email)
    if await _get_user_by_email(db, email) is not None:
        raise ConflictError(
            "A user with this e-mail already exists.",
            error_code="EMAIL_ALREADY_REGISTERED",
        )
    role = UserRole(payload.role)
    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role=role,
        is_active=True,
        is_verified=role != UserRole.DOCTOR,
        license_number=payload.license_number if role == UserRole.DOCTOR else None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def login(db: AsyncSession, email: str, password: str) -> dict:
    """Authenticate a user and return a fresh token pair."""
    normalised = _normalise_email(email)
    user = await _get_user_by_email(db, normalised)
    if user is None:
        dummy_verify()
        logger.warning("auth.login.failure", reason="unknown_email")
        raise InvalidCredentialsError("Incorrect e-mail or password.")
    if not verify_password(password, user.hashed_password):
        logger.warning("auth.login.failure", reason="bad_password", user_id=str(user.id))
        raise InvalidCredentialsError("Incorrect e-mail or password.")
    if not user.is_active:
        logger.warning("auth.login.failure", reason="disabled", user_id=str(user.id))
        raise AccountDisabledError("This account is disabled.")

    user.last_login_at = utcnow()
    tokens = await _issue_token_pair(db, user)
    await db.commit()
    await db.refresh(user)
    tokens["user"] = user
    return tokens


async def refresh(db: AsyncSession, refresh_token: str) -> dict:
    """Rotate a refresh token, detecting reuse of a revoked token."""
    try:
        payload = decode_token(refresh_token, expected_type="refresh")
    except TokenExpiredError:
        logger.warning("auth.token.invalid", reason="expired")
        raise
    except InvalidTokenError:
        logger.warning("auth.token.invalid", reason="decode")
        raise

    token_hash = hash_refresh_token(refresh_token)
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    stored = result.scalar_one_or_none()
    if stored is None:
        logger.warning("auth.token.invalid", reason="unknown_refresh")
        raise InvalidTokenError("The token is invalid.")

    user_id = uuid.UUID(payload["sub"])

    if stored.revoked_at is not None:
        # Reuse of an already-rotated token: revoke the whole family.
        await _revoke_all_refresh_tokens(db, user_id)
        await db.commit()
        logger.warning("auth.refresh.reuse_detected", user_id=str(user_id))
        raise InvalidTokenError("The token is invalid.")

    if stored.expires_at <= utcnow():
        raise TokenExpiredError("The token has expired.")

    user = await db.get(User, user_id)
    if user is None:
        raise InvalidTokenError("The token is invalid.")
    if not user.is_active:
        raise AccountDisabledError("This account is disabled.")

    tokens = await _issue_token_pair(db, user)
    new_jti = decode_token(tokens["refresh_token"])["jti"]
    stored.revoked_at = utcnow()
    stored.replaced_by_jti = new_jti
    await db.commit()
    await db.refresh(user)
    tokens["user"] = user
    return tokens


async def logout(db: AsyncSession, refresh_token: str) -> None:
    """Revoke a single refresh token. Idempotent."""
    token_hash = hash_refresh_token(refresh_token)
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    stored = result.scalar_one_or_none()
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = utcnow()
    await db.commit()


async def change_password(
    db: AsyncSession, user: User, current_password: str, new_password: str
) -> None:
    """Change a user's password and revoke all of their refresh tokens."""
    if not verify_password(current_password, user.hashed_password):
        raise WrongPasswordError("The current password is incorrect.")
    user.hashed_password = hash_password(new_password)
    await _revoke_all_refresh_tokens(db, user.id)
    await db.commit()
