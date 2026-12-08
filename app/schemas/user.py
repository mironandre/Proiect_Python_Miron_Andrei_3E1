"""User administration and assignment schemas (§5.0.3)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import UserRole
from app.schemas.auth import RegisterRequest, UserRead


class AdminUserCreate(RegisterRequest):
    """Admin user creation; role may also be ``admin``."""

    role: UserRole
    is_verified: bool | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    license_number: str | None = Field(default=None, min_length=1, max_length=64)


class UserStatusUpdate(BaseModel):
    is_active: bool


class AssignmentCreate(BaseModel):
    doctor_id: UUID
    patient_id: UUID


class AssignmentRead(BaseModel):
    id: UUID
    doctor: UserRead
    patient: UserRead
    is_active: bool
    created_at: datetime
    ended_at: datetime | None

    model_config = {"from_attributes": True}


class AssignedPatientSummary(BaseModel):
    patient: UserRead
    assigned_at: datetime
    active_plans: int
    last_session_at: datetime | None
    pending_reviews: int
