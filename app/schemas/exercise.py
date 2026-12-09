"""Exercise catalog schemas and validators (§5.0.4)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import (
    BodyRegion,
    CameraView,
    Laterality,
    PeakDirection,
)
from app.utils.landmarks import LANDMARK_INDEX

_CODE_PATTERN = r"^[a-z0-9_]{3,64}$"

CompensationCode = Literal[
    "trunk_lateral_lean",
    "trunk_forward_lean",
    "hip_drop",
    "shoulder_hike",
    "knee_valgus",
    "bilateral_asymmetry",
]


def _validate_left_triplet(landmarks: tuple[str, str, str]) -> tuple[str, str, str]:
    """Every landmark must be a valid left-side MediaPipe name; all distinct."""
    for name in landmarks:
        if name not in LANDMARK_INDEX:
            raise ValueError(f"Unknown MediaPipe landmark: {name!r}.")
        if not name.startswith("left_"):
            raise ValueError(f"Angle landmark {name!r} must start with 'left_'.")
    if len(set(landmarks)) != 3:
        raise ValueError("The three landmarks of an angle must be distinct.")
    return landmarks


class PrimaryAngle(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    landmarks: tuple[str, str, str]  # (proximal, VERTEX, distal); all left-side
    requires_3d: bool = False

    @field_validator("landmarks")
    @classmethod
    def _check_landmarks(cls, value: tuple[str, str, str]) -> tuple[str, str, str]:
        return _validate_left_triplet(value)


class SecondaryAngle(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    landmarks: tuple[str, str, str]

    @field_validator("landmarks")
    @classmethod
    def _check_landmarks(cls, value: tuple[str, str, str]) -> tuple[str, str, str]:
        return _validate_left_triplet(value)


class CompensationRule(BaseModel):
    code: CompensationCode
    enabled: bool = True
    threshold_deg: float = Field(gt=0)
    min_duration_ms: int = Field(default=300, ge=50, le=5000)
    medium_factor: float = Field(default=1.25, gt=1)
    high_factor: float = Field(default=1.75)

    @model_validator(mode="after")
    def _check_factors(self) -> CompensationRule:
        if self.high_factor <= self.medium_factor:
            raise ValueError("high_factor must be greater than medium_factor.")
        return self


def _validate_angle_block(
    *,
    min_angle: float,
    max_angle: float,
    tolerance: float,
) -> None:
    if not (0 <= min_angle < max_angle <= 180):
        raise ValueError("Angles must satisfy 0 <= min_angle < max_angle <= 180.")
    if not (0 < tolerance <= (max_angle - min_angle) / 2):
        raise ValueError("tolerance must be > 0 and <= (max_angle - min_angle) / 2.")


def _validate_durations(
    *, target_ms: int, min_ms: int, max_ms: int
) -> None:
    if not (0 < min_ms <= target_ms <= max_ms <= 30000):
        raise ValueError(
            "Durations must satisfy 0 < min <= target <= max <= 30000 ms."
        )


def _validate_compensation_rules(
    rules: list[CompensationRule], laterality: Laterality | str
) -> None:
    codes = [r.code for r in rules]
    if len(set(codes)) != len(codes):
        raise ValueError("Compensation rule codes must be unique.")
    lat = laterality.value if isinstance(laterality, Laterality) else str(laterality)
    if "bilateral_asymmetry" in codes and lat != "bilateral":
        raise ValueError(
            "bilateral_asymmetry is only valid for a bilateral exercise."
        )


class ExerciseCreate(BaseModel):
    code: str = Field(pattern=_CODE_PATTERN)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1)
    body_region: BodyRegion
    target_joints: list[str] = Field(min_length=1)
    laterality: Laterality
    recommended_camera_view: CameraView = CameraView.ANY
    primary_angle: PrimaryAngle
    secondary_angles: list[SecondaryAngle] = Field(default_factory=list)
    peak_direction: PeakDirection
    min_angle: float
    max_angle: float
    tolerance: float
    target_sets: int = Field(ge=1, le=20)
    target_reps: int = Field(ge=1, le=100)
    target_rep_duration_ms: int
    min_rep_duration_ms: int
    max_rep_duration_ms: int
    allow_overshoot: bool = True
    min_visibility: float | None = Field(default=None, ge=0.1, le=0.95)
    compensation_rules: list[CompensationRule] = Field(default_factory=list)

    @field_validator("target_joints")
    @classmethod
    def _check_joints(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("target_joints must not be empty.")
        for joint in value:
            if not joint or len(joint) > 32:
                raise ValueError("Each target joint must be 1..32 characters.")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> ExerciseCreate:
        _validate_angle_block(
            min_angle=self.min_angle,
            max_angle=self.max_angle,
            tolerance=self.tolerance,
        )
        _validate_durations(
            target_ms=self.target_rep_duration_ms,
            min_ms=self.min_rep_duration_ms,
            max_ms=self.max_rep_duration_ms,
        )
        _validate_compensation_rules(self.compensation_rules, self.laterality)
        return self


class ExerciseRead(ExerciseCreate):
    id: UUID
    required_landmarks: list[str]
    target_peak_deg: float
    rest_angle_deg: float
    target_rom_deg: float
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_model(cls, exercise: Any) -> ExerciseRead:
        """Build the read schema from an ``Exercise`` ORM row (derives fields)."""
        direction = (
            exercise.peak_direction.value
            if isinstance(exercise.peak_direction, PeakDirection)
            else exercise.peak_direction
        )
        if direction == "increase":
            target_peak, rest = exercise.max_angle, exercise.min_angle
        else:
            target_peak, rest = exercise.min_angle, exercise.max_angle
        return cls(
            id=exercise.id,
            code=exercise.code,
            name=exercise.name,
            description=exercise.description,
            body_region=exercise.body_region,
            target_joints=exercise.target_joints,
            laterality=exercise.laterality,
            recommended_camera_view=exercise.recommended_camera_view,
            primary_angle=PrimaryAngle.model_validate(exercise.primary_angle),
            secondary_angles=[
                SecondaryAngle.model_validate(s) for s in exercise.secondary_angles
            ],
            peak_direction=exercise.peak_direction,
            min_angle=exercise.min_angle,
            max_angle=exercise.max_angle,
            tolerance=exercise.tolerance,
            target_sets=exercise.target_sets,
            target_reps=exercise.target_reps,
            target_rep_duration_ms=exercise.target_rep_duration_ms,
            min_rep_duration_ms=exercise.min_rep_duration_ms,
            max_rep_duration_ms=exercise.max_rep_duration_ms,
            allow_overshoot=exercise.allow_overshoot,
            min_visibility=exercise.min_visibility,
            compensation_rules=[
                CompensationRule.model_validate(r) for r in exercise.compensation_rules
            ],
            required_landmarks=exercise.required_landmarks,
            target_peak_deg=target_peak,
            rest_angle_deg=rest,
            target_rom_deg=exercise.max_angle - exercise.min_angle,
            is_active=exercise.is_active,
            created_by=exercise.created_by,
            created_at=exercise.created_at,
            updated_at=exercise.updated_at,
        )


class ExerciseUpdate(BaseModel):
    """Every field optional; validators run on the merged result in the service."""

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, min_length=1)
    body_region: BodyRegion | None = None
    target_joints: list[str] | None = None
    laterality: Laterality | None = None
    recommended_camera_view: CameraView | None = None
    primary_angle: PrimaryAngle | None = None
    secondary_angles: list[SecondaryAngle] | None = None
    peak_direction: PeakDirection | None = None
    min_angle: float | None = None
    max_angle: float | None = None
    tolerance: float | None = None
    target_sets: int | None = Field(default=None, ge=1, le=20)
    target_reps: int | None = Field(default=None, ge=1, le=100)
    target_rep_duration_ms: int | None = None
    min_rep_duration_ms: int | None = None
    max_rep_duration_ms: int | None = None
    allow_overshoot: bool | None = None
    min_visibility: float | None = Field(default=None, ge=0.1, le=0.95)
    compensation_rules: list[CompensationRule] | None = None


def validate_exercise_fields(data: dict[str, Any]) -> None:
    """Run the cross-field exercise validators on a merged attribute dict.

    Used by the service when an :class:`ExerciseUpdate` merges onto an existing
    exercise and when an :class:`EffectiveTargets` merge must be re-validated.
    """
    _validate_angle_block(
        min_angle=data["min_angle"],
        max_angle=data["max_angle"],
        tolerance=data["tolerance"],
    )
    _validate_durations(
        target_ms=data["target_rep_duration_ms"],
        min_ms=data["min_rep_duration_ms"],
        max_ms=data["max_rep_duration_ms"],
    )
    rules = [
        r if isinstance(r, CompensationRule) else CompensationRule.model_validate(r)
        for r in data.get("compensation_rules", [])
    ]
    _validate_compensation_rules(rules, data["laterality"])
