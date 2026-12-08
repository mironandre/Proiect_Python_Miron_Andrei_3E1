"""Password hashing, JWT encode/decode and refresh-token hashing (§3.2)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.core.config import get_settings
from app.core.errors import InvalidTokenError, TokenExpiredError

_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def _bcrypt_rounds() -> int:
    return get_settings().BCRYPT_ROUNDS


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt (cost = ``BCRYPT_ROUNDS``)."""
    return _pwd_context.hash(password, rounds=_bcrypt_rounds())


def verify_password(password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    try:
        return _pwd_context.verify(password, hashed_password)
    except ValueError:
        return False


# A pre-computed hash used to equalise timing when the user is unknown (§5.1).
_DUMMY_HASH = _pwd_context.hash("dummy-password-for-timing", rounds=4)


def dummy_verify() -> None:
    """Run a bcrypt verification to equalise timing for unknown accounts."""
    _pwd_context.verify("dummy-password-for-timing", _DUMMY_HASH)


def _now() -> datetime:
    return datetime.now(UTC)


def _create_token(
    subject: str,
    role: str,
    token_type: str,
    expires_delta: timedelta,
) -> tuple[str, str, datetime]:
    """Build a signed JWT; return ``(token, jti, expires_at)``."""
    settings = get_settings()
    issued_at = _now()
    expires_at = issued_at + expires_delta
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": token_type,
        "jti": jti,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_at


def create_access_token(subject: str, role: str) -> tuple[str, str, datetime]:
    """Create an access token; return ``(token, jti, expires_at)``."""
    settings = get_settings()
    return _create_token(
        subject,
        role,
        "access",
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def create_refresh_token(subject: str, role: str) -> tuple[str, str, datetime]:
    """Create a refresh token; return ``(token, jti, expires_at)``."""
    settings = get_settings()
    return _create_token(
        subject,
        role,
        "refresh",
        timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


def decode_token(token: str, *, expected_type: str | None = None) -> dict[str, Any]:
    """Decode and validate a JWT, raising :class:`AppError` subclasses on failure."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("The token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("The token is invalid.") from exc

    if expected_type is not None and payload.get("type") != expected_type:
        raise InvalidTokenError("The token has an unexpected type.")
    return payload


def hash_refresh_token(token: str) -> str:
    """Return the SHA-256 hex digest of a refresh token for storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
