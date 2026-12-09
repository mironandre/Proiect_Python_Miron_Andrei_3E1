"""Rehabilitation plan and plan-exercise models (§4.4.5-4.4.6)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TimestampMixin, UUIDPKMixin
from app.models.enums import PlanStatus


class RehabilitationPlan(UUIDPKMixin, TimestampMixin, Base):
    """A personalised rehabilitation plan authored by a doctor for a patient."""

    __tablename__ = "rehabilitation_plans"

    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    clinical_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    schedule: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status: Mapped[PlanStatus] = mapped_column(
        SAEnum(PlanStatus, native_enum=False, create_constraint=True, length=12),
        nullable=False,
        default=PlanStatus.ACTIVE,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        Index("ix_plans_patient_status", "patient_id", "status"),
        Index("ix_plans_doctor", "doctor_id"),
    )


class PlanExercise(UUIDPKMixin, TimestampMixin, Base):
    """An exercise inside a plan, with optional per-patient overrides."""

    __tablename__ = "plan_exercises"

    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rehabilitation_plans.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("exercises.id", ondelete="RESTRICT"), nullable=False
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    target_sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_angle: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_angle: Mapped[float | None] = mapped_column(Float, nullable=True)
    tolerance: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_rep_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_rep_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_rep_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allow_overshoot: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    compensation_overrides: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONType, nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("plan_id", "exercise_id", name="uq_plan_exercise"),
        UniqueConstraint("plan_id", "order_index", name="uq_plan_order"),
    )
