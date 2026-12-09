"""Exercise catalog model (§4.4.4)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TimestampMixin, UUIDPKMixin
from app.models.enums import BodyRegion, CameraView, Laterality, PeakDirection


class Exercise(UUIDPKMixin, TimestampMixin, Base):
    """A catalog exercise with its biomechanical definition."""

    __tablename__ = "exercises"

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    body_region: Mapped[BodyRegion] = mapped_column(
        SAEnum(BodyRegion, native_enum=False, create_constraint=True, length=16),
        nullable=False,
    )
    target_joints: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    laterality: Mapped[Laterality] = mapped_column(
        SAEnum(Laterality, native_enum=False, create_constraint=True, length=12),
        nullable=False,
    )
    recommended_camera_view: Mapped[CameraView] = mapped_column(
        SAEnum(CameraView, native_enum=False, create_constraint=True, length=10),
        nullable=False,
        default=CameraView.ANY,
    )
    primary_angle: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    secondary_angles: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    peak_direction: Mapped[PeakDirection] = mapped_column(
        SAEnum(PeakDirection, native_enum=False, create_constraint=True, length=10),
        nullable=False,
    )
    min_angle: Mapped[float] = mapped_column(Float, nullable=False)
    max_angle: Mapped[float] = mapped_column(Float, nullable=False)
    tolerance: Mapped[float] = mapped_column(Float, nullable=False)
    target_sets: Mapped[int] = mapped_column(Integer, nullable=False)
    target_reps: Mapped[int] = mapped_column(Integer, nullable=False)
    target_rep_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    min_rep_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    max_rep_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    allow_overshoot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_visibility: Mapped[float | None] = mapped_column(Float, nullable=True)
    compensation_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    required_landmarks: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    __table_args__ = (
        Index("ix_exercises_body_region", "body_region"),
        Index("ix_exercises_active", "is_active"),
    )
