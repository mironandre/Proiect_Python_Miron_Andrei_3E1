"""Test data factories for exercises and plans (Phase 2+)."""

from __future__ import annotations

import copy
import uuid
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PlanStatus
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.user import User
from app.utils.landmarks import derive_required_landmarks

# Default exercise spec based on the §6.11 shoulder_abduction seed.
_DEFAULT_EXERCISE: dict[str, Any] = {
    "code": "shoulder_abduction",
    "name": "Shoulder Abduction",
    "description": "Raise both arms sideways to the target height.",
    "body_region": "shoulder",
    "target_joints": ["shoulder"],
    "laterality": "bilateral",
    "recommended_camera_view": "frontal",
    "primary_angle": {
        "name": "shoulder_abduction",
        "landmarks": ["left_hip", "left_shoulder", "left_elbow"],
        "requires_3d": False,
    },
    "secondary_angles": [
        {
            "name": "elbow_extension",
            "landmarks": ["left_shoulder", "left_elbow", "left_wrist"],
            "requires_3d": False,
        }
    ],
    "peak_direction": "increase",
    "min_angle": 20,
    "max_angle": 150,
    "tolerance": 10,
    "target_sets": 3,
    "target_reps": 10,
    "target_rep_duration_ms": 3500,
    "min_rep_duration_ms": 2500,
    "max_rep_duration_ms": 4500,
    "allow_overshoot": True,
    "min_visibility": None,
    "compensation_rules": [
        {"code": "trunk_lateral_lean", "threshold_deg": 12, "min_duration_ms": 300},
        {"code": "shoulder_hike", "threshold_deg": 8, "min_duration_ms": 300},
        {"code": "bilateral_asymmetry", "threshold_deg": 15, "min_duration_ms": 300},
    ],
}


async def create_exercise(
    db: AsyncSession, created_by: User, **overrides: Any
) -> Exercise:
    """Insert an exercise directly, deriving ``required_landmarks``."""
    spec = copy.deepcopy(_DEFAULT_EXERCISE)
    spec.update(overrides)
    spec.setdefault("code", f"ex_{uuid.uuid4().hex[:8]}")
    required = derive_required_landmarks(spec)
    exercise = Exercise(
        code=spec["code"],
        name=spec["name"],
        description=spec["description"],
        body_region=spec["body_region"],
        target_joints=spec["target_joints"],
        laterality=spec["laterality"],
        recommended_camera_view=spec["recommended_camera_view"],
        primary_angle=spec["primary_angle"],
        secondary_angles=spec["secondary_angles"],
        peak_direction=spec["peak_direction"],
        min_angle=spec["min_angle"],
        max_angle=spec["max_angle"],
        tolerance=spec["tolerance"],
        target_sets=spec["target_sets"],
        target_reps=spec["target_reps"],
        target_rep_duration_ms=spec["target_rep_duration_ms"],
        min_rep_duration_ms=spec["min_rep_duration_ms"],
        max_rep_duration_ms=spec["max_rep_duration_ms"],
        allow_overshoot=spec["allow_overshoot"],
        min_visibility=spec["min_visibility"],
        compensation_rules=spec["compensation_rules"],
        required_landmarks=required,
        is_active=spec.get("is_active", True),
        created_by=created_by.id,
    )
    db.add(exercise)
    await db.commit()
    await db.refresh(exercise)
    return exercise


async def create_plan(
    db: AsyncSession,
    patient: User,
    doctor: User,
    exercises: list[Exercise],
    *,
    status: PlanStatus = PlanStatus.ACTIVE,
    start_date: date | None = None,
    end_date: date | None = None,
    schedule: dict | None = None,
) -> RehabilitationPlan:
    """Insert a plan with the given exercises directly."""
    plan = RehabilitationPlan(
        patient_id=patient.id,
        doctor_id=doctor.id,
        title="Test Plan",
        clinical_notes=None,
        start_date=start_date or date.today(),
        end_date=end_date,
        schedule=schedule or {"days_of_week": ["MON", "WED", "FRI"]},
        status=status,
        version=1,
    )
    db.add(plan)
    await db.flush()
    for i, exercise in enumerate(exercises):
        db.add(
            PlanExercise(plan_id=plan.id, exercise_id=exercise.id, order_index=i)
        )
    await db.commit()
    await db.refresh(plan)
    return plan
