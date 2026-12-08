"""Authentication and token schemas (§5.0.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.models.enums import UserRole

_MIN_PASSWORD_BYTES = 8
_MAX_PASSWORD_BYTES = 72


def _validate_password_policy(value: str) -> str:
    """Enforce the password policy: 8..72 bytes, >=1 letter, >=1 digit (§1.7)."""
    byte_length = len(value.encode("utf-8"))
    if byte_length < _MIN_PASSWORD_BYTES or byte_length > _MAX_PASSWORD_BYTES:
        raise ValueError("Password must be between 8 and 72 bytes (UTF-8).")
    if not any(ch.isalpha() for ch in value):
        raise ValueError("Password must contain at least one letter.")
    if not any(ch.isdigit() for ch in value):
        raise ValueError("Password must contain at least one digit.")
    return value


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["patient", "doctor"]
    license_number: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return _validate_password_policy(value)

    @model_validator(mode="after")
    def _license_required_for_doctor(self) -> RegisterRequest:
        if self.role == "doctor" and not self.license_number:
            raise ValueError("license_number is required when role is 'doctor'.")
        return self


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return _validate_password_policy(value)


class UserRead(BaseModel):
    id: UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    is_verified: bool
    license_number: str | None
    created_at: datetime
    last_login_at: datetime | None

    model_config = {"from_attributes": True}


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserRead


class TokenValidation(BaseModel):
    valid: bool
    user_id: UUID
    role: UserRole
    expires_at: datetime
