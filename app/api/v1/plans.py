"""Rehabilitation plan routes (P1-P11)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, Pagination, require_roles
from app.core.errors import DoctorNotVerifiedError, ForbiddenError
from app.models.enums import PlanStatus, UserRole
from app.schemas.common import Page
from app.schemas.plan import (
    AssignedTarget,
    PlanCreate,
    PlanExerciseCreate,
    PlanExerciseOrder,
    PlanExerciseRead,
    PlanExerciseUpdate,
    PlanRead,
    PlanSummary,
    PlanUpdate,
)
from app.services import plan_service

router = APIRouter(tags=["plans"])


def _require_plan_author(user: CurrentUser) -> object:
    """Allow verified doctors and admins to create/modify plans."""
    if user.role == UserRole.ADMIN:
        return user
    if user.role == UserRole.DOCTOR:
        if not user.is_verified:
            raise DoctorNotVerifiedError("Your doctor account is not verified.")
        return user
    raise ForbiddenError("You do not have access to this resource.")


PlanAuthor = Annotated[object, Depends(_require_plan_author)]
PatientOnly = Annotated[object, Depends(require_roles(UserRole.PATIENT))]


# --- /plans ----------------------------------------------------------------


@router.post("/plans", response_model=PlanRead, status_code=status.HTTP_201_CREATED)
async def create_plan(payload: PlanCreate, db: DbSession, author: PlanAuthor) -> PlanRead:
    plan = await plan_service.create_plan(db, author, payload)  # type: ignore[arg-type]
    return await plan_service.build_plan_read(db, plan)


@router.get("/plans", response_model=Page[PlanSummary])
async def list_plans(
    db: DbSession,
    pagination: Pagination,
    current: CurrentUser,
    patient_id: Annotated[UUID | None, Query()] = None,
    status_filter: Annotated[PlanStatus | None, Query(alias="status")] = None,
    doctor_id: Annotated[UUID | None, Query()] = None,
) -> Page[PlanSummary]:
    plans, total = await plan_service.list_plans(
        db,
        current,
        patient_id=patient_id,
        status=status_filter,
        doctor_id=doctor_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    items = []
    for plan in plans:
        count = await plan_service.exercise_count(db, plan.id)
        items.append(
            PlanSummary(
                id=plan.id,
                patient_id=plan.patient_id,
                doctor_id=plan.doctor_id,
                title=plan.title,
                status=plan.status,
                start_date=plan.start_date,
                end_date=plan.end_date,
                exercise_count=count,
                version=plan.version,
            )
        )
    return Page[PlanSummary](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get("/plans/{plan_id}", response_model=PlanRead)
async def get_plan(plan_id: UUID, db: DbSession, current: CurrentUser) -> PlanRead:
    plan = await plan_service.read_plan(db, current, plan_id)
    return await plan_service.build_plan_read(db, plan)


@router.patch("/plans/{plan_id}", response_model=PlanRead)
async def update_plan(
    plan_id: UUID, payload: PlanUpdate, db: DbSession, author: PlanAuthor
) -> PlanRead:
    plan = await plan_service.update_plan(db, author, plan_id, payload)  # type: ignore[arg-type]
    return await plan_service.build_plan_read(db, plan)


@router.post(
    "/plans/{plan_id}/exercises",
    response_model=PlanExerciseRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_plan_exercise(
    plan_id: UUID, payload: PlanExerciseCreate, db: DbSession, author: PlanAuthor
) -> PlanExerciseRead:
    pe = await plan_service.add_plan_exercise(db, author, plan_id, payload)  # type: ignore[arg-type]
    return await plan_service.plan_exercise_read(db, pe)


@router.patch(
    "/plans/{plan_id}/exercises/{plan_exercise_id}", response_model=PlanExerciseRead
)
async def update_plan_exercise(
    plan_id: UUID,
    plan_exercise_id: UUID,
    payload: PlanExerciseUpdate,
    db: DbSession,
    author: PlanAuthor,
) -> PlanExerciseRead:
    pe = await plan_service.update_plan_exercise(
        db, author, plan_id, plan_exercise_id, payload  # type: ignore[arg-type]
    )
    return await plan_service.plan_exercise_read(db, pe)


@router.delete(
    "/plans/{plan_id}/exercises/{plan_exercise_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_plan_exercise(
    plan_id: UUID, plan_exercise_id: UUID, db: DbSession, author: PlanAuthor
) -> None:
    await plan_service.remove_plan_exercise(
        db, author, plan_id, plan_exercise_id  # type: ignore[arg-type]
    )


@router.put("/plans/{plan_id}/exercises/order", response_model=PlanRead)
async def reorder_plan_exercises(
    plan_id: UUID, payload: PlanExerciseOrder, db: DbSession, author: PlanAuthor
) -> PlanRead:
    plan = await plan_service.reorder_plan_exercises(
        db, author, plan_id, payload.ordered_plan_exercise_ids  # type: ignore[arg-type]
    )
    return await plan_service.build_plan_read(db, plan)


# --- /patients/me ----------------------------------------------------------


@router.get("/patients/me/plans", response_model=Page[PlanRead])
async def my_plans(
    db: DbSession,
    pagination: Pagination,
    patient: PatientOnly,
    status_filter: Annotated[str, Query(alias="status")] = "active",
) -> Page[PlanRead]:
    patient_user = patient  # type: ignore[assignment]
    status_value = None if status_filter == "all" else PlanStatus(status_filter)
    plans, total = await plan_service.list_plans(
        db,
        patient_user,
        patient_id=None,
        status=status_value,
        doctor_id=None,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    items = [await plan_service.build_plan_read(db, p) for p in plans]
    return Page[PlanRead](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get("/patients/me/plans/{plan_id}", response_model=PlanRead)
async def my_plan(plan_id: UUID, db: DbSession, patient: PatientOnly) -> PlanRead:
    patient_user = patient  # type: ignore[assignment]
    plan = await plan_service.read_plan(db, patient_user, plan_id)
    return await plan_service.build_plan_read(db, plan)


@router.get("/patients/me/targets", response_model=list[AssignedTarget])
async def my_targets(db: DbSession, patient: PatientOnly) -> list[AssignedTarget]:
    patient_user = patient  # type: ignore[assignment]
    return await plan_service.list_active_targets(db, patient_user.id)
