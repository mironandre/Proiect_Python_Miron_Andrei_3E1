"""Rehabilitation plan schemas and validators (§5.0.4)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import Laterality, PeakDirection, PlanStatus
from app.schemas.exercise import (
    CompensationRule,
    ExerciseRead,
    PrimaryAngle,
    SecondaryAngle,
)

DayOfWeek = Literal["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


class Schedule(BaseModel):
    days_of_week: list[DayOfWeek] = Field(min_length=1)

    @field_validator("days_of_week")
    @classmethod
    def _unique_days(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("days_of_week must be unique.")
        return value


class PlanExerciseCreate(BaseModel):
    exercise_id: UUID
    order_index: int | None = Field(default=None, ge=0)
    target_sets: int | None = Field(default=None, ge=1, le=20)
    target_reps: int | None = Field(default=None, ge=1, le=100)
    min_angle: float | None = None
    max_angle: float | None = None
    tolerance: float | None = None
    target_rep_duration_ms: int | None = None
    min_rep_duration_ms: int | None = None
    max_rep_duration_ms: int | None = None
    allow_overshoot: bool | None = None
    compensation_overrides: list[CompensationRule] | None = None
    notes: str | None = Field(default=None, max_length=1000)


class PlanExerciseUpdate(BaseModel):
    order_index: int | None = Field(default=None, ge=0)
    target_sets: int | None = Field(default=None, ge=1, le=20)
    target_reps: int | None = Field(default=None, ge=1, le=100)
    min_angle: float | None = None
    max_angle: float | None = None
    tolerance: float | None = None
    target_rep_duration_ms: int | None = None
    min_rep_duration_ms: int | None = None
    max_rep_duration_ms: int | None = None
    allow_overshoot: bool | None = None
    compensation_overrides: list[CompensationRule] | None = None
    notes: str | None = Field(default=None, max_length=1000)


class EffectiveTargets(BaseModel):
    """Result of merging an exercise with plan overrides (re-validated)."""

    exercise_id: UUID
    exercise_code: str
    exercise_name: str
    laterality: Laterality
    peak_direction: PeakDirection
    primary_angle: PrimaryAngle
    secondary_angles: list[SecondaryAngle]
    min_angle: float
    max_angle: float
    tolerance: float
    target_peak_deg: float
    rest_angle_deg: float
    target_rom_deg: float
    target_sets: int
    target_reps: int
    expected_reps: int
    target_rep_duration_ms: int
    min_rep_duration_ms: int
    max_rep_duration_ms: int
    allow_overshoot: bool
    min_visibility: float | None
    compensation_rules: list[CompensationRule]
    required_landmarks: list[str]


class PlanExerciseRead(BaseModel):
    id: UUID
    order_index: int
    exercise: ExerciseRead
    overrides: dict[str, Any]
    effective: EffectiveTargets
    notes: str | None


class PlanCreate(BaseModel):
    patient_id: UUID
    doctor_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    clinical_notes: str | None = Field(default=None, max_length=5000)
    start_date: date
    end_date: date | None = None
    schedule: Schedule
    status: PlanStatus = PlanStatus.ACTIVE
    exercises: list[PlanExerciseCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> PlanCreate:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        ids = [e.exercise_id for e in self.exercises]
        if len(set(ids)) != len(ids):
            raise ValueError("exercise_id values must be unique within a plan.")
        return self


class PlanUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    clinical_notes: str | None = Field(default=None, max_length=5000)
    start_date: date | None = None
    end_date: date | None = None
    schedule: Schedule | None = None
    status: PlanStatus | None = None


class PlanRead(BaseModel):
    id: UUID
    patient_id: UUID
    doctor_id: UUID
    title: str
    clinical_notes: str | None
    start_date: date
    end_date: date | None
    schedule: Schedule
    status: PlanStatus
    version: int
    exercises: list[PlanExerciseRead]
    created_at: datetime
    updated_at: datetime


class PlanSummary(BaseModel):
    id: UUID
    patient_id: UUID
    doctor_id: UUID
    title: str
    status: PlanStatus
    start_date: date
    end_date: date | None
    exercise_count: int
    version: int


class AssignedTarget(BaseModel):
    plan_id: UUID
    plan_title: str
    plan_exercise_id: UUID
    exercise: ExerciseRead
    effective: EffectiveTargets
    schedule: Schedule


class PlanExerciseOrder(BaseModel):
    ordered_plan_exercise_ids: list[UUID] = Field(min_length=1)
