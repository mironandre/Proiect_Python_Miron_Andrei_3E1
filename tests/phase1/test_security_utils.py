"""Security helper unit tests: hashing, JWT claims, refresh hashing."""

from __future__ import annotations

import pytest

from app.core.errors import InvalidTokenError, TokenExpiredError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def test_hash_and_verify_password():
    hashed = hash_password("Password123")
    assert hashed != "Password123"
    assert verify_password("Password123", hashed) is True


def test_verify_wrong_password():
    hashed = hash_password("Password123")
    assert verify_password("WrongPass9", hashed) is False


def test_access_token_claims():
    token, jti, _ = create_access_token("user-sub", "patient")
    payload = decode_token(token, expected_type="access")
    assert payload["sub"] == "user-sub"
    assert payload["role"] == "patient"
    assert payload["type"] == "access"
    assert payload["jti"] == jti
    assert "iat" in payload
    assert "exp" in payload


def test_tampered_token_is_invalid():
    token, _, _ = create_access_token("user-sub", "patient")
    tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
    with pytest.raises(InvalidTokenError):
        decode_token(tampered)


def test_wrong_type_token_rejected():
    refresh, _, _ = create_refresh_token("user-sub", "patient")
    with pytest.raises(InvalidTokenError):
        decode_token(refresh, expected_type="access")


def test_expired_token_rejected(monkeypatch):
    from datetime import timedelta

    import app.core.security as security

    # Create a token that is already expired via a negative lifetime.
    orig = security._create_token

    def _short(subject, role, token_type, _delta):
        return orig(subject, role, token_type, timedelta(seconds=-5))

    monkeypatch.setattr(security, "_create_token", _short)
    token, _, _ = create_access_token("user-sub", "patient")
    with pytest.raises(TokenExpiredError):
        decode_token(token)


def test_refresh_hash_is_sha256_hex():
    token, _, _ = create_refresh_token("user-sub", "patient")
    digest = hash_refresh_token(token)
    assert len(digest) == 64
    int(digest, 16)  # must be valid hex
