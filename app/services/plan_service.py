"""Rehabilitation plan use-cases: CRUD, effective-target resolution, versioning."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationAppError,
)
from app.models.enums import NotificationType, PlanStatus, UserRole
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.user import User
from app.schemas.exercise import (
    CompensationRule,
    ExerciseRead,
    PrimaryAngle,
    SecondaryAngle,
    validate_exercise_fields,
)
from app.schemas.plan import (
    EffectiveTargets,
    PlanCreate,
    PlanExerciseCreate,
    PlanExerciseRead,
    PlanExerciseUpdate,
    PlanUpdate,
)
from app.services import notification_service, user_service
from app.utils.landmarks import derive_required_landmarks

_OVERRIDE_SCALARS = (
    "target_sets",
    "target_reps",
    "min_angle",
    "max_angle",
    "tolerance",
    "target_rep_duration_ms",
    "min_rep_duration_ms",
    "max_rep_duration_ms",
    "allow_overshoot",
)


# --- effective targets -----------------------------------------------------


def _merge_compensation_rules(
    base: list[dict], overrides: list[dict] | None
) -> list[CompensationRule]:
    """Overrides replace the rule with the same code and add new codes."""
    merged: dict[str, CompensationRule] = {
        r["code"]: CompensationRule.model_validate(r) for r in base
    }
    if overrides:
        for raw in overrides:
            rule = CompensationRule.model_validate(raw)
            merged[rule.code] = rule
    return list(merged.values())


def resolve_effective_targets(
    plan_exercise: PlanExercise, exercise: Exercise
) -> EffectiveTargets:
    """Merge exercise defaults with plan overrides and re-validate (§2.5)."""
    values: dict = {
        "target_sets": exercise.target_sets,
        "target_reps": exercise.target_reps,
        "min_angle": exercise.min_angle,
        "max_angle": exercise.max_angle,
        "tolerance": exercise.tolerance,
        "target_rep_duration_ms": exercise.target_rep_duration_ms,
        "min_rep_duration_ms": exercise.min_rep_duration_ms,
        "max_rep_duration_ms": exercise.max_rep_duration_ms,
        "allow_overshoot": exercise.allow_overshoot,
    }
    for field in _OVERRIDE_SCALARS:
        override = getattr(plan_exercise, field)
        if override is not None:
            values[field] = override

    comp_rules = _merge_compensation_rules(
        exercise.compensation_rules, plan_exercise.compensation_overrides
    )

    # Re-validate the merged definition with the exercise validators.
    try:
        validate_exercise_fields(
            {
                "min_angle": values["min_angle"],
                "max_angle": values["max_angle"],
                "tolerance": values["tolerance"],
                "target_rep_duration_ms": values["target_rep_duration_ms"],
                "min_rep_duration_ms": values["min_rep_duration_ms"],
                "max_rep_duration_ms": values["max_rep_duration_ms"],
                "laterality": exercise.laterality,
                "compensation_rules": [r.model_dump() for r in comp_rules],
            }
        )
    except ValueError as exc:
        raise ValidationAppError(
            f"Plan override produces an invalid exercise: {exc}"
        ) from exc

    direction = exercise.peak_direction
    direction_value = direction.value if hasattr(direction, "value") else direction
    if direction_value == "increase":
        target_peak, rest = values["max_angle"], values["min_angle"]
    else:
        target_peak, rest = values["min_angle"], values["max_angle"]

    required = derive_required_landmarks(
        {
            "laterality": exercise.laterality,
            "primary_angle": exercise.primary_angle,
            "secondary_angles": exercise.secondary_angles,
            "compensation_rules": [r.model_dump() for r in comp_rules],
        }
    )

    return EffectiveTargets(
        exercise_id=exercise.id,
        exercise_code=exercise.code,
        exercise_name=exercise.name,
        laterality=exercise.laterality,
        peak_direction=exercise.peak_direction,
        primary_angle=PrimaryAngle.model_validate(exercise.primary_angle),
        secondary_angles=[
            SecondaryAngle.model_validate(s) for s in exercise.secondary_angles
        ],
        min_angle=values["min_angle"],
        max_angle=values["max_angle"],
        tolerance=values["tolerance"],
        target_peak_deg=target_peak,
        rest_angle_deg=rest,
        target_rom_deg=values["max_angle"] - values["min_angle"],
        target_sets=values["target_sets"],
        target_reps=values["target_reps"],
        expected_reps=values["target_sets"] * values["target_reps"],
        target_rep_duration_ms=values["target_rep_duration_ms"],
        min_rep_duration_ms=values["min_rep_duration_ms"],
        max_rep_duration_ms=values["max_rep_duration_ms"],
        allow_overshoot=values["allow_overshoot"],
        min_visibility=exercise.min_visibility,
        compensation_rules=comp_rules,
        required_landmarks=required,
    )


def _overrides_dict(plan_exercise: PlanExercise) -> dict:
    """Return only the non-null override fields of a plan exercise."""
    result: dict = {}
    for field in _OVERRIDE_SCALARS:
        value = getattr(plan_exercise, field)
        if value is not None:
            result[field] = value
    if plan_exercise.compensation_overrides is not None:
        result["compensation_overrides"] = plan_exercise.compensation_overrides
    return result


async def plan_exercise_read(
    db: AsyncSession, plan_exercise: PlanExercise
) -> PlanExerciseRead:
    """Build the read view of a single plan exercise with effective targets."""
    exercise = await db.get(Exercise, plan_exercise.exercise_id)
    if exercise is None:
        raise NotFoundError("Resource not found.")
    return PlanExerciseRead(
        id=plan_exercise.id,
        order_index=plan_exercise.order_index,
        exercise=ExerciseRead.from_model(exercise),
        overrides=_overrides_dict(plan_exercise),
        effective=resolve_effective_targets(plan_exercise, exercise),
        notes=plan_exercise.notes,
    )


# --- scope / fetch helpers -------------------------------------------------


async def _get_plan_for_write(
    db: AsyncSession, actor: User, plan_id: uuid.UUID
) -> RehabilitationPlan:
    """Load a plan a doctor/admin may modify, enforcing scope (§5.3)."""
    plan = await db.get(RehabilitationPlan, plan_id)
    if plan is None:
        raise NotFoundError("Resource not found.")
    if actor.role == UserRole.DOCTOR:
        await user_service.assert_doctor_patient_access(db, actor.id, plan.patient_id)
    return plan


async def _load_plan_exercises(
    db: AsyncSession, plan_id: uuid.UUID
) -> list[PlanExercise]:
    rows = await db.execute(
        select(PlanExercise)
        .where(PlanExercise.plan_id == plan_id)
        .order_by(PlanExercise.order_index)
    )
    return list(rows.scalars().all())


async def build_plan_read(db: AsyncSession, plan: RehabilitationPlan):
    from app.schemas.plan import PlanRead, Schedule

    plan_exercises = await _load_plan_exercises(db, plan.id)
    exercises = [await plan_exercise_read(db, pe) for pe in plan_exercises]
    return PlanRead(
        id=plan.id,
        patient_id=plan.patient_id,
        doctor_id=plan.doctor_id,
        title=plan.title,
        clinical_notes=plan.clinical_notes,
        start_date=plan.start_date,
        end_date=plan.end_date,
        schedule=Schedule.model_validate(plan.schedule),
        status=plan.status,
        version=plan.version,
        exercises=exercises,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


# --- create ----------------------------------------------------------------


async def _resolve_author_doctor_id(
    db: AsyncSession, actor: User, patient_id: uuid.UUID, doctor_id: uuid.UUID | None
) -> uuid.UUID:
    """Resolve and validate the plan author doctor id (P1 rules)."""
    if actor.role == UserRole.DOCTOR:
        if doctor_id is not None and doctor_id != actor.id:
            raise ValidationAppError("A doctor must omit doctor_id or send their own id.")
        await user_service.assert_doctor_patient_access(db, actor.id, patient_id)
        return actor.id
    # Admin: must pass a doctor_id of an actively assigned doctor.
    if doctor_id is None:
        raise ValidationAppError("doctor_id is required when an admin creates a plan.")
    if not await user_service.is_assigned(db, doctor_id, patient_id):
        raise ValidationAppError(
            "doctor_id must be an actively assigned doctor of the patient."
        )
    return doctor_id


async def create_plan(
    db: AsyncSession, actor: User, payload: PlanCreate
) -> RehabilitationPlan:
    """Create a plan with its exercises (P1)."""
    patient = await db.get(User, payload.patient_id)
    if patient is None or patient.role != UserRole.PATIENT:
        raise NotFoundError("Resource not found.")

    author_id = await _resolve_author_doctor_id(
        db, actor, payload.patient_id, payload.doctor_id
    )

    plan = RehabilitationPlan(
        patient_id=payload.patient_id,
        doctor_id=author_id,
        title=payload.title,
        clinical_notes=payload.clinical_notes,
        start_date=payload.start_date,
        end_date=payload.end_date,
        schedule=payload.schedule.model_dump(),
        status=payload.status,
        version=1,
    )
    db.add(plan)
    await db.flush()

    next_order = 0
    for item in payload.exercises:
        exercise = await _validated_plan_exercise_target(db, item)
        order = item.order_index if item.order_index is not None else next_order
        next_order = max(next_order, order + 1)
        db.add(_build_plan_exercise(plan.id, exercise.id, order, item))

    await notification_service.notify(
        db,
        user_id=payload.patient_id,
        type=NotificationType.PLAN_CREATED,
        title="New rehabilitation plan",
        body=f"A new plan '{plan.title}' was created for you.",
        data={"plan_id": str(plan.id)},
    )
    await db.commit()
    await db.refresh(plan)
    return plan


async def _validated_plan_exercise_target(
    db: AsyncSession, item: PlanExerciseCreate
) -> Exercise:
    exercise = await db.get(Exercise, item.exercise_id)
    if exercise is None or not exercise.is_active:
        raise NotFoundError("Resource not found.")
    # Validate the override merge up-front so invalid plans are rejected early.
    _check_override_merge(exercise, item)
    return exercise


def _build_plan_exercise(
    plan_id: uuid.UUID, exercise_id: uuid.UUID, order: int, item: PlanExerciseCreate
) -> PlanExercise:
    return PlanExercise(
        plan_id=plan_id,
        exercise_id=exercise_id,
        order_index=order,
        target_sets=item.target_sets,
        target_reps=item.target_reps,
        min_angle=item.min_angle,
        max_angle=item.max_angle,
        tolerance=item.tolerance,
        target_rep_duration_ms=item.target_rep_duration_ms,
        min_rep_duration_ms=item.min_rep_duration_ms,
        max_rep_duration_ms=item.max_rep_duration_ms,
        allow_overshoot=item.allow_overshoot,
        compensation_overrides=(
            [r.model_dump() for r in item.compensation_overrides]
            if item.compensation_overrides is not None
            else None
        ),
        notes=item.notes,
    )


def _check_override_merge(exercise: Exercise, item) -> None:
    """Validate an override merge by constructing a transient plan exercise."""
    transient = PlanExercise(
        plan_id=uuid.uuid4(),
        exercise_id=exercise.id,
        order_index=0,
        target_sets=item.target_sets,
        target_reps=item.target_reps,
        min_angle=item.min_angle,
        max_angle=item.max_angle,
        tolerance=item.tolerance,
        target_rep_duration_ms=item.target_rep_duration_ms,
        min_rep_duration_ms=item.min_rep_duration_ms,
        max_rep_duration_ms=item.max_rep_duration_ms,
        allow_overshoot=item.allow_overshoot,
        compensation_overrides=(
            [r.model_dump() for r in item.compensation_overrides]
            if item.compensation_overrides is not None
            else None
        ),
    )
    resolve_effective_targets(transient, exercise)


# --- read / list -----------------------------------------------------------


async def read_plan(
    db: AsyncSession, actor: User, plan_id: uuid.UUID
) -> RehabilitationPlan:
    plan = await db.get(RehabilitationPlan, plan_id)
    if plan is None:
        raise NotFoundError("Resource not found.")
    if actor.role == UserRole.PATIENT:
        if plan.patient_id != actor.id:
            raise NotFoundError("Resource not found.")
    elif actor.role == UserRole.DOCTOR:
        await user_service.assert_doctor_patient_access(db, actor.id, plan.patient_id)
    return plan


async def list_plans(
    db: AsyncSession,
    actor: User,
    *,
    patient_id: uuid.UUID | None,
    status: PlanStatus | None,
    doctor_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[RehabilitationPlan], int]:
    """List plans scoped to the caller (P2)."""
    conditions = []
    if actor.role == UserRole.PATIENT:
        conditions.append(RehabilitationPlan.patient_id == actor.id)
    elif actor.role == UserRole.DOCTOR:
        assigned = await user_service.list_assigned_patient_ids(db, actor.id)
        if not assigned:
            return [], 0
        conditions.append(RehabilitationPlan.patient_id.in_(assigned))
        if patient_id is not None:
            conditions.append(RehabilitationPlan.patient_id == patient_id)
    else:  # admin
        if patient_id is not None:
            conditions.append(RehabilitationPlan.patient_id == patient_id)
        if doctor_id is not None:
            conditions.append(RehabilitationPlan.doctor_id == doctor_id)
    if status is not None:
        conditions.append(RehabilitationPlan.status == status)

    base = select(RehabilitationPlan).where(*conditions)
    count_stmt = (
        select(func.count()).select_from(RehabilitationPlan).where(*conditions)
    )
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(RehabilitationPlan.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def exercise_count(db: AsyncSession, plan_id: uuid.UUID) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(PlanExercise)
            .where(PlanExercise.plan_id == plan_id)
        )
    ).scalar_one()


# --- update ----------------------------------------------------------------

_PLAN_TRANSITIONS = {
    PlanStatus.ACTIVE: {PlanStatus.ACTIVE, PlanStatus.PAUSED, PlanStatus.COMPLETED},
    PlanStatus.PAUSED: {PlanStatus.PAUSED, PlanStatus.ACTIVE, PlanStatus.COMPLETED},
    PlanStatus.COMPLETED: {PlanStatus.COMPLETED},
}


async def update_plan(
    db: AsyncSession, actor: User, plan_id: uuid.UUID, payload: PlanUpdate
) -> RehabilitationPlan:
    """Update plan metadata/status (P4)."""
    plan = await _get_plan_for_write(db, actor, plan_id)
    data = payload.model_dump(exclude_unset=True)

    if "status" in data and data["status"] is not None:
        new_status = PlanStatus(data["status"])
        if new_status not in _PLAN_TRANSITIONS[plan.status]:
            raise ConflictError(
                "Invalid plan status transition.",
                error_code="INVALID_PLAN_TRANSITION",
            )
        plan.status = new_status

    if "title" in data and data["title"] is not None:
        plan.title = data["title"]
    if "clinical_notes" in data:
        plan.clinical_notes = data["clinical_notes"]
    if "start_date" in data and data["start_date"] is not None:
        plan.start_date = data["start_date"]
    if "end_date" in data:
        plan.end_date = data["end_date"]
    if "schedule" in data and data["schedule"] is not None:
        plan.schedule = data["schedule"]

    if plan.end_date is not None and plan.end_date < plan.start_date:
        raise ValidationAppError("end_date must be on or after start_date.")

    plan.version += 1
    await notification_service.notify(
        db,
        user_id=plan.patient_id,
        type=NotificationType.PLAN_UPDATED,
        title="Rehabilitation plan updated",
        body=f"Your plan '{plan.title}' was updated.",
        data={"plan_id": str(plan.id)},
    )
    await db.commit()
    await db.refresh(plan)
    return plan


# --- plan exercise operations ----------------------------------------------


async def add_plan_exercise(
    db: AsyncSession, actor: User, plan_id: uuid.UUID, payload: PlanExerciseCreate
) -> PlanExercise:
    """Add an exercise to a plan (P5)."""
    plan = await _get_plan_for_write(db, actor, plan_id)
    exercise = await _validated_plan_exercise_target(db, payload)

    existing = await db.execute(
        select(PlanExercise.id).where(
            PlanExercise.plan_id == plan_id,
            PlanExercise.exercise_id == exercise.id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ConflictError(
            "This exercise is already in the plan.",
            error_code="EXERCISE_ALREADY_IN_PLAN",
        )

    max_order = (
        await db.execute(
            select(func.max(PlanExercise.order_index)).where(
                PlanExercise.plan_id == plan_id
            )
        )
    ).scalar_one()
    order = (
        payload.order_index
        if payload.order_index is not None
        else (max_order + 1 if max_order is not None else 0)
    )

    plan_exercise = _build_plan_exercise(plan_id, exercise.id, order, payload)
    db.add(plan_exercise)
    plan.version += 1
    await db.commit()
    await db.refresh(plan_exercise)
    return plan_exercise


async def _get_plan_exercise(
    db: AsyncSession, plan_id: uuid.UUID, plan_exercise_id: uuid.UUID
) -> PlanExercise:
    pe = await db.get(PlanExercise, plan_exercise_id)
    if pe is None or pe.plan_id != plan_id:
        raise NotFoundError("Resource not found.")
    return pe


async def update_plan_exercise(
    db: AsyncSession,
    actor: User,
    plan_id: uuid.UUID,
    plan_exercise_id: uuid.UUID,
    payload: PlanExerciseUpdate,
) -> PlanExercise:
    """Update a plan exercise's overrides (P6); null explicitly clears."""
    plan = await _get_plan_for_write(db, actor, plan_id)
    pe = await _get_plan_exercise(db, plan_id, plan_exercise_id)
    data = payload.model_dump(exclude_unset=True)

    for field in _OVERRIDE_SCALARS:
        if field in data:
            setattr(pe, field, data[field])
    if "compensation_overrides" in data:
        value = data["compensation_overrides"]
        pe.compensation_overrides = value
    if "order_index" in data and data["order_index"] is not None:
        pe.order_index = data["order_index"]
    if "notes" in data:
        pe.notes = data["notes"]

    # Re-validate the merged result.
    exercise = await db.get(Exercise, pe.exercise_id)
    resolve_effective_targets(pe, exercise)

    plan.version += 1
    await notification_service.notify(
        db,
        user_id=plan.patient_id,
        type=NotificationType.PLAN_UPDATED,
        title="Rehabilitation plan updated",
        body=f"Your plan '{plan.title}' was updated.",
        data={"plan_id": str(plan.id)},
    )
    await db.commit()
    await db.refresh(pe)
    return pe


async def remove_plan_exercise(
    db: AsyncSession, actor: User, plan_id: uuid.UUID, plan_exercise_id: uuid.UUID
) -> None:
    """Remove a plan exercise (P7)."""
    plan = await _get_plan_for_write(db, actor, plan_id)
    pe = await _get_plan_exercise(db, plan_id, plan_exercise_id)

    count = await exercise_count(db, plan_id)
    if count <= 1:
        raise ConflictError(
            "A plan must contain at least one exercise.",
            error_code="PLAN_REQUIRES_EXERCISE",
        )
    if await _plan_exercise_has_sessions(db, plan_exercise_id):
        raise ConflictError(
            "This plan exercise is referenced by sessions.",
            error_code="PLAN_EXERCISE_HAS_SESSIONS",
        )
    await db.execute(delete(PlanExercise).where(PlanExercise.id == pe.id))
    plan.version += 1
    await db.commit()


async def _plan_exercise_has_sessions(
    db: AsyncSession, plan_exercise_id: uuid.UUID
) -> bool:
    """Return True when any session references the plan exercise (Phase 3+)."""
    try:
        from app.models.session import ExerciseSession
    except ImportError:
        return False
    row = await db.execute(
        select(ExerciseSession.id)
        .where(ExerciseSession.plan_exercise_id == plan_exercise_id)
        .limit(1)
    )
    return row.scalar_one_or_none() is not None


async def reorder_plan_exercises(
    db: AsyncSession,
    actor: User,
    plan_id: uuid.UUID,
    ordered_ids: list[uuid.UUID],
) -> RehabilitationPlan:
    """Reorder a plan's exercises (P8); the list must be a permutation."""
    plan = await _get_plan_for_write(db, actor, plan_id)
    plan_exercises = await _load_plan_exercises(db, plan_id)
    current_ids = {pe.id for pe in plan_exercises}
    if set(ordered_ids) != current_ids or len(ordered_ids) != len(plan_exercises):
        raise ValidationAppError(
            "ordered_plan_exercise_ids must be a permutation of the plan's exercises."
        )
    by_id = {pe.id: pe for pe in plan_exercises}
    # Two-pass assignment to avoid transient unique-constraint violations.
    offset = len(plan_exercises) + 1
    for i, pe_id in enumerate(ordered_ids):
        by_id[pe_id].order_index = offset + i
    await db.flush()
    for i, pe_id in enumerate(ordered_ids):
        by_id[pe_id].order_index = i
    plan.version += 1
    await db.commit()
    await db.refresh(plan)
    return plan


# --- patient targets (P11) -------------------------------------------------


async def list_active_targets(db: AsyncSession, patient_id: uuid.UUID):
    """Resolve effective targets for active plans whose range contains today."""
    from app.schemas.plan import AssignedTarget, Schedule

    today = date.today()
    stmt = select(RehabilitationPlan).where(
        RehabilitationPlan.patient_id == patient_id,
        RehabilitationPlan.status == PlanStatus.ACTIVE,
        RehabilitationPlan.start_date <= today,
    )
    plans = list((await db.execute(stmt)).scalars().all())
    results: list[AssignedTarget] = []
    for plan in plans:
        if plan.end_date is not None and plan.end_date < today:
            continue
        for pe in await _load_plan_exercises(db, plan.id):
            exercise = await db.get(Exercise, pe.exercise_id)
            results.append(
                AssignedTarget(
                    plan_id=plan.id,
                    plan_title=plan.title,
                    plan_exercise_id=pe.id,
                    exercise=ExerciseRead.from_model(exercise),
                    effective=resolve_effective_targets(pe, exercise),
                    schedule=Schedule.model_validate(plan.schedule),
                )
            )
    return results


def plan_is_startable(plan: RehabilitationPlan, today: date | None = None) -> bool:
    """True when the plan is active and today falls in its date range (§5.4.1)."""
    today = today or date.today()
    if plan.status != PlanStatus.ACTIVE:
        return False
    if plan.start_date > today:
        return False
    if plan.end_date is not None and plan.end_date < today:
        return False
    return True
