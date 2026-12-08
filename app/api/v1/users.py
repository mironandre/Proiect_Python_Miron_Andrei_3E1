"""User, assignment and doctor/patient convenience routes (U1-U11)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, Pagination, require_roles
from app.core.errors import ForbiddenError, NotFoundError
from app.models.enums import UserRole
from app.schemas.auth import UserRead
from app.schemas.common import Page
from app.schemas.user import (
    AdminUserCreate,
    AssignedPatientSummary,
    AssignmentCreate,
    AssignmentRead,
    UserStatusUpdate,
    UserUpdate,
)
from app.services import user_service

router = APIRouter(tags=["users"])

AdminUser = Annotated[object, Depends(require_roles(UserRole.ADMIN))]


# --- /users ----------------------------------------------------------------


@router.get("/users", response_model=Page[UserRead])
async def list_users(
    db: DbSession,
    pagination: Pagination,
    _admin: AdminUser,
    role: Annotated[UserRole | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    is_verified: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
) -> Page[UserRead]:
    users, total = await user_service.list_users(
        db,
        role=role,
        is_active=is_active,
        is_verified=is_verified,
        q=q,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return Page[UserRead](
        items=[UserRead.model_validate(u) for u in users],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: AdminUserCreate, db: DbSession, _admin: AdminUser
) -> UserRead:
    user = await user_service.create_user(db, payload)
    return UserRead.model_validate(user)


@router.get("/users/{user_id}", response_model=UserRead)
async def get_user(user_id: UUID, db: DbSession, current: CurrentUser) -> UserRead:
    if current.role == UserRole.ADMIN:
        user = await user_service.get_user_or_404(db, user_id)
    elif current.role == UserRole.PATIENT:
        if user_id != current.id:
            raise NotFoundError("Resource not found.")
        user = current
    else:  # doctor
        if user_id == current.id:
            user = current
        else:
            await user_service.assert_doctor_patient_access(db, current.id, user_id)
            user = await user_service.get_user_or_404(db, user_id)
    return UserRead.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserRead)
async def update_user(
    user_id: UUID, payload: UserUpdate, db: DbSession, current: CurrentUser
) -> UserRead:
    if current.role != UserRole.ADMIN and user_id != current.id:
        raise NotFoundError("Resource not found.")
    if current.role == UserRole.ADMIN and user_id != current.id:
        user = await user_service.get_user_or_404(db, user_id)
    else:
        user = current
    updated = await user_service.update_user(db, user, payload)
    return UserRead.model_validate(updated)


@router.patch("/users/{user_id}/status", response_model=UserRead)
async def set_user_status(
    user_id: UUID, payload: UserStatusUpdate, db: DbSession, _admin: AdminUser
) -> UserRead:
    # _admin is the acting admin (require_roles returns the user).
    admin = _admin  # type: ignore[assignment]
    user = await user_service.get_user_or_404(db, user_id)
    updated = await user_service.set_user_status(db, admin, user, payload.is_active)
    return UserRead.model_validate(updated)


@router.post("/users/{user_id}/verify", response_model=UserRead)
async def verify_user(user_id: UUID, db: DbSession, _admin: AdminUser) -> UserRead:
    user = await user_service.get_user_or_404(db, user_id)
    updated = await user_service.verify_doctor(db, user)
    return UserRead.model_validate(updated)


# --- /assignments ----------------------------------------------------------


@router.post(
    "/assignments", response_model=AssignmentRead, status_code=status.HTTP_201_CREATED
)
async def create_assignment(
    payload: AssignmentCreate, db: DbSession, _admin: AdminUser
) -> AssignmentRead:
    admin = _admin  # type: ignore[assignment]
    assignment = await user_service.create_assignment(
        db, admin, payload.doctor_id, payload.patient_id
    )
    return await _assignment_read(db, assignment)


@router.get("/assignments", response_model=Page[AssignmentRead])
async def list_assignments(
    db: DbSession,
    pagination: Pagination,
    current: CurrentUser,
    doctor_id: Annotated[UUID | None, Query()] = None,
    patient_id: Annotated[UUID | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> Page[AssignmentRead]:
    if current.role == UserRole.ADMIN:
        pass
    elif current.role == UserRole.DOCTOR:
        doctor_id = current.id
    elif current.role == UserRole.PATIENT:
        patient_id = current.id
    else:
        raise ForbiddenError("You do not have access to this resource.")

    assignments, total = await user_service.list_assignments(
        db,
        doctor_id=doctor_id,
        patient_id=patient_id,
        is_active=is_active,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    items = [await _assignment_read(db, a) for a in assignments]
    return Page[AssignmentRead](
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: UUID, db: DbSession, _admin: AdminUser
) -> None:
    await user_service.end_assignment(db, assignment_id)


# --- /doctors/me, /patients/me ---------------------------------------------


@router.get("/doctors/me/patients", response_model=Page[AssignedPatientSummary])
async def my_patients(
    db: DbSession,
    pagination: Pagination,
    doctor: Annotated[object, Depends(require_roles(UserRole.DOCTOR))],
    q: Annotated[str | None, Query()] = None,
) -> Page[AssignedPatientSummary]:
    doctor_user = doctor  # type: ignore[assignment]
    rows, total = await user_service.list_assigned_patients(
        db, doctor_user.id, q=q, limit=pagination.limit, offset=pagination.offset
    )
    items = [
        AssignedPatientSummary(
            patient=UserRead.model_validate(patient),
            assigned_at=assignment.created_at,
            active_plans=0,
            last_session_at=None,
            pending_reviews=0,
        )
        for patient, assignment in rows
    ]
    return Page[AssignedPatientSummary](
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/patients/me/doctors", response_model=list[UserRead])
async def my_doctors(
    db: DbSession,
    patient: Annotated[object, Depends(require_roles(UserRole.PATIENT))],
) -> list[UserRead]:
    patient_user = patient  # type: ignore[assignment]
    doctors = await user_service.list_patient_doctors(db, patient_user.id)
    return [UserRead.model_validate(d) for d in doctors]


async def _assignment_read(db: DbSession, assignment) -> AssignmentRead:
    doctor = await user_service.get_user_or_404(db, assignment.doctor_id)
    patient = await user_service.get_user_or_404(db, assignment.patient_id)
    return AssignmentRead(
        id=assignment.id,
        doctor=UserRead.model_validate(doctor),
        patient=UserRead.model_validate(patient),
        is_active=assignment.is_active,
        created_at=assignment.created_at,
        ended_at=assignment.ended_at,
    )
