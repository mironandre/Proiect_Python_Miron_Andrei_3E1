"""Exercise catalog use-cases: CRUD, ownership, ``required_landmarks`` derivation."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.models.enums import BodyRegion, Laterality, PeakDirection, UserRole
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.user import User
from app.schemas.exercise import (
    CompensationRule,
    ExerciseCreate,
    ExerciseUpdate,
    PrimaryAngle,
    SecondaryAngle,
    validate_exercise_fields,
)
from app.utils.landmarks import derive_required_landmarks

_MUTABLE_FIELDS = (
    "name",
    "description",
    "body_region",
    "target_joints",
    "laterality",
    "recommended_camera_view",
    "peak_direction",
    "min_angle",
    "max_angle",
    "tolerance",
    "target_sets",
    "target_reps",
    "target_rep_duration_ms",
    "min_rep_duration_ms",
    "max_rep_duration_ms",
    "allow_overshoot",
    "min_visibility",
)


def _rule_dicts(rules: list[CompensationRule]) -> list[dict]:
    return [r.model_dump() for r in rules]


def _recompute_landmarks(exercise: Exercise) -> None:
    """Recompute and store ``required_landmarks`` from the current definition."""
    exercise.required_landmarks = derive_required_landmarks(
        {
            "laterality": exercise.laterality,
            "primary_angle": exercise.primary_angle,
            "secondary_angles": exercise.secondary_angles,
            "compensation_rules": exercise.compensation_rules,
        }
    )


async def create_exercise(
    db: AsyncSession, actor: User, payload: ExerciseCreate
) -> Exercise:
    """Create a catalog exercise (E1)."""
    existing = await db.execute(select(Exercise).where(Exercise.code == payload.code))
    if existing.scalar_one_or_none() is not None:
        raise ConflictError(
            "An exercise with this code already exists.",
            error_code="EXERCISE_CODE_EXISTS",
        )

    exercise = Exercise(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        body_region=payload.body_region,
        target_joints=payload.target_joints,
        laterality=payload.laterality,
        recommended_camera_view=payload.recommended_camera_view,
        primary_angle=payload.primary_angle.model_dump(),
        secondary_angles=[s.model_dump() for s in payload.secondary_angles],
        peak_direction=payload.peak_direction,
        min_angle=payload.min_angle,
        max_angle=payload.max_angle,
        tolerance=payload.tolerance,
        target_sets=payload.target_sets,
        target_reps=payload.target_reps,
        target_rep_duration_ms=payload.target_rep_duration_ms,
        min_rep_duration_ms=payload.min_rep_duration_ms,
        max_rep_duration_ms=payload.max_rep_duration_ms,
        allow_overshoot=payload.allow_overshoot,
        min_visibility=payload.min_visibility,
        compensation_rules=_rule_dicts(payload.compensation_rules),
        required_landmarks=[],
        is_active=True,
        created_by=actor.id,
    )
    _recompute_landmarks(exercise)
    db.add(exercise)
    await db.commit()
    await db.refresh(exercise)
    return exercise


async def get_exercise_or_404(db: AsyncSession, exercise_id: uuid.UUID) -> Exercise:
    exercise = await db.get(Exercise, exercise_id)
    if exercise is None:
        raise NotFoundError("Resource not found.")
    return exercise


async def _patient_can_read_inactive(
    db: AsyncSession, patient_id: uuid.UUID, exercise_id: uuid.UUID
) -> bool:
    """True when an inactive exercise is part of one of the patient's plans."""
    stmt = (
        select(PlanExercise.id)
        .join(RehabilitationPlan, PlanExercise.plan_id == RehabilitationPlan.id)
        .where(
            RehabilitationPlan.patient_id == patient_id,
            PlanExercise.exercise_id == exercise_id,
        )
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none() is not None


async def read_exercise(
    db: AsyncSession, actor: User, exercise_id: uuid.UUID
) -> Exercise:
    """Read a single exercise with the visibility rules of E3."""
    exercise = await get_exercise_or_404(db, exercise_id)
    if exercise.is_active:
        return exercise
    if actor.role in (UserRole.ADMIN, UserRole.DOCTOR):
        return exercise
    # Patient: inactive exercise is visible only if in one of their plans.
    if await _patient_can_read_inactive(db, actor.id, exercise_id):
        return exercise
    raise NotFoundError("Resource not found.")


async def list_exercises(
    db: AsyncSession,
    actor: User,
    *,
    q: str | None,
    body_region: BodyRegion | None,
    laterality: Laterality | None,
    is_active: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[Exercise], int]:
    """List exercises with filters (E2)."""
    conditions = []
    # Only doctor/admin may request inactive or all; patients see active only.
    if actor.role == UserRole.PATIENT:
        conditions.append(Exercise.is_active.is_(True))
    elif is_active is not None:
        conditions.append(Exercise.is_active.is_(is_active))
    else:
        conditions.append(Exercise.is_active.is_(True))

    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            or_(
                func.lower(Exercise.name).like(pattern),
                func.lower(Exercise.code).like(pattern),
            )
        )
    if body_region is not None:
        conditions.append(Exercise.body_region == body_region)
    if laterality is not None:
        conditions.append(Exercise.laterality == laterality)

    base = select(Exercise).where(*conditions)
    count_stmt = select(func.count()).select_from(Exercise).where(*conditions)
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(base.order_by(Exercise.code).limit(limit).offset(offset))
    ).scalars().all()
    return list(rows), total


def _assert_owner(actor: User, exercise: Exercise) -> None:
    if actor.role == UserRole.ADMIN:
        return
    if actor.role == UserRole.DOCTOR and exercise.created_by == actor.id:
        return
    # A valid doctor editing someone else's exercise ⇒ 404 (no existence leak).
    raise NotFoundError("Resource not found.")


async def update_exercise(
    db: AsyncSession, actor: User, exercise_id: uuid.UUID, payload: ExerciseUpdate
) -> Exercise:
    """Update an exercise (E4); validators run on the merged result."""
    exercise = await get_exercise_or_404(db, exercise_id)
    _assert_owner(actor, exercise)

    data = payload.model_dump(exclude_unset=True)
    for field in _MUTABLE_FIELDS:
        if field in data:
            setattr(exercise, field, data[field])
    if "primary_angle" in data and data["primary_angle"] is not None:
        exercise.primary_angle = PrimaryAngle.model_validate(
            data["primary_angle"]
        ).model_dump()
    if "secondary_angles" in data and data["secondary_angles"] is not None:
        exercise.secondary_angles = [
            SecondaryAngle.model_validate(s).model_dump()
            for s in data["secondary_angles"]
        ]
    if "compensation_rules" in data and data["compensation_rules"] is not None:
        exercise.compensation_rules = [
            CompensationRule.model_validate(r).model_dump()
            for r in data["compensation_rules"]
        ]

    _validate_merged_exercise(exercise)
    _recompute_landmarks(exercise)
    await db.commit()
    await db.refresh(exercise)
    return exercise


def _validate_merged_exercise(exercise: Exercise) -> None:
    from app.core.errors import ValidationAppError

    try:
        validate_exercise_fields(
            {
                "min_angle": exercise.min_angle,
                "max_angle": exercise.max_angle,
                "tolerance": exercise.tolerance,
                "target_rep_duration_ms": exercise.target_rep_duration_ms,
                "min_rep_duration_ms": exercise.min_rep_duration_ms,
                "max_rep_duration_ms": exercise.max_rep_duration_ms,
                "laterality": exercise.laterality,
                "compensation_rules": exercise.compensation_rules,
            }
        )
    except ValueError as exc:
        raise ValidationAppError(str(exc)) from exc


async def deactivate_exercise(
    db: AsyncSession, actor: User, exercise_id: uuid.UUID
) -> None:
    """Soft-delete an exercise (E5)."""
    exercise = await get_exercise_or_404(db, exercise_id)
    _assert_owner(actor, exercise)
    exercise.is_active = False
    await db.commit()


# --- read helpers ----------------------------------------------------------


def target_peak_and_rest(exercise: Exercise) -> tuple[float, float]:
    """Return (target_peak_deg, rest_angle_deg) from peak_direction."""
    direction = (
        exercise.peak_direction.value
        if isinstance(exercise.peak_direction, PeakDirection)
        else exercise.peak_direction
    )
    if direction == "increase":
        return exercise.max_angle, exercise.min_angle
    return exercise.min_angle, exercise.max_angle
