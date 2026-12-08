"""User administration, assignments and doctor-patient scope helpers."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.db.base import utcnow
from app.models.enums import (
    NotificationType,
    UserRole,
)
from app.models.user import DoctorPatientAssignment, RefreshToken, User
from app.schemas.user import AdminUserCreate, UserUpdate
from app.services import notification_service

logger = get_logger("user")


# --- scope helpers ---------------------------------------------------------


async def is_assigned(db: AsyncSession, doctor_id: uuid.UUID, patient_id: uuid.UUID) -> bool:
    """Return True when an active assignment links the doctor and patient."""
    result = await db.execute(
        select(DoctorPatientAssignment.id).where(
            DoctorPatientAssignment.doctor_id == doctor_id,
            DoctorPatientAssignment.patient_id == patient_id,
            DoctorPatientAssignment.is_active.is_(True),
        )
    )
    return result.scalar_one_or_none() is not None


async def list_assigned_patient_ids(
    db: AsyncSession, doctor_id: uuid.UUID
) -> list[uuid.UUID]:
    """Return the ids of all patients actively assigned to a doctor."""
    result = await db.execute(
        select(DoctorPatientAssignment.patient_id).where(
            DoctorPatientAssignment.doctor_id == doctor_id,
            DoctorPatientAssignment.is_active.is_(True),
        )
    )
    return list(result.scalars().all())


async def assert_doctor_patient_access(
    db: AsyncSession, doctor_id: uuid.UUID, patient_id: uuid.UUID
) -> None:
    """Raise 404 when a doctor has no active assignment to a patient (§1.7)."""
    if not await is_assigned(db, doctor_id, patient_id):
        raise NotFoundError("Resource not found.")


# --- user reads ------------------------------------------------------------


async def get_user_or_404(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("Resource not found.")
    return user


async def list_users(
    db: AsyncSession,
    *,
    role: UserRole | None,
    is_active: bool | None,
    is_verified: bool | None,
    q: str | None,
    limit: int,
    offset: int,
) -> tuple[list[User], int]:
    """List users with filters and pagination (U1)."""
    conditions = []
    if role is not None:
        conditions.append(User.role == role)
    if is_active is not None:
        conditions.append(User.is_active.is_(is_active))
    if is_verified is not None:
        conditions.append(User.is_verified.is_(is_verified))
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            or_(
                func.lower(User.email).like(pattern),
                func.lower(User.full_name).like(pattern),
            )
        )

    base = select(User)
    count_stmt = select(func.count()).select_from(User)
    if conditions:
        base = base.where(*conditions)
        count_stmt = count_stmt.where(*conditions)

    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(User.created_at).limit(limit).offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def create_user(db: AsyncSession, payload: AdminUserCreate) -> User:
    """Create a user as an admin (U2)."""
    from app.core.security import hash_password

    email = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise ConflictError(
            "A user with this e-mail already exists.",
            error_code="EMAIL_ALREADY_REGISTERED",
        )
    role = UserRole(payload.role)
    if payload.is_verified is not None:
        is_verified = payload.is_verified
    else:
        is_verified = role != UserRole.DOCTOR
    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role=role,
        is_active=True,
        is_verified=is_verified,
        license_number=payload.license_number if role == UserRole.DOCTOR else None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def update_user(db: AsyncSession, user: User, payload: UserUpdate) -> User:
    """Apply a partial profile update (U4)."""
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.license_number is not None:
        user.license_number = payload.license_number
    await db.commit()
    await db.refresh(user)
    return user


async def set_user_status(
    db: AsyncSession, actor: User, user: User, is_active: bool
) -> User:
    """Activate or deactivate a user (U5); deactivation revokes refresh tokens."""
    if not is_active and user.id == actor.id:
        raise ConflictError(
            "An admin cannot deactivate their own account.",
            error_code="CANNOT_DEACTIVATE_SELF",
        )
    user.is_active = is_active
    if not is_active:
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=utcnow())
        )
    await db.commit()
    await db.refresh(user)
    return user


async def verify_doctor(db: AsyncSession, user: User) -> User:
    """Mark a doctor as verified (U6) and notify them."""
    if user.role != UserRole.DOCTOR:
        raise ConflictError("The target user is not a doctor.", error_code="NOT_A_DOCTOR")
    user.is_verified = True
    await notification_service.notify(
        db,
        user_id=user.id,
        type=NotificationType.DOCTOR_VERIFIED,
        title="Account verified",
        body="Your doctor account has been verified.",
    )
    await db.commit()
    await db.refresh(user)
    return user


# --- assignments -----------------------------------------------------------


async def create_assignment(
    db: AsyncSession, actor: User, doctor_id: uuid.UUID, patient_id: uuid.UUID
) -> DoctorPatientAssignment:
    """Create or re-activate a doctor-patient assignment (U7)."""
    doctor = await db.get(User, doctor_id)
    if doctor is None or doctor.role != UserRole.DOCTOR:
        raise NotFoundError("Resource not found.")
    patient = await db.get(User, patient_id)
    if patient is None or patient.role != UserRole.PATIENT:
        raise NotFoundError("Resource not found.")
    if not doctor.is_verified:
        raise ConflictError(
            "The doctor is not verified.", error_code="DOCTOR_NOT_VERIFIED"
        )

    result = await db.execute(
        select(DoctorPatientAssignment).where(
            DoctorPatientAssignment.doctor_id == doctor_id,
            DoctorPatientAssignment.patient_id == patient_id,
        )
    )
    assignment = result.scalar_one_or_none()
    if assignment is not None:
        if assignment.is_active:
            raise ConflictError(
                "An active assignment already exists.",
                error_code="ASSIGNMENT_EXISTS",
            )
        assignment.is_active = True
        assignment.ended_at = None
        assignment.assigned_by = actor.id
    else:
        assignment = DoctorPatientAssignment(
            doctor_id=doctor_id,
            patient_id=patient_id,
            assigned_by=actor.id,
            is_active=True,
        )
        db.add(assignment)

    for recipient in (doctor_id, patient_id):
        await notification_service.notify(
            db,
            user_id=recipient,
            type=NotificationType.ASSIGNMENT_CREATED,
            title="New assignment",
            body="A doctor-patient assignment was created.",
            data={"patient_id": str(patient_id)},
        )
    await db.commit()
    await db.refresh(assignment)
    return assignment


async def end_assignment(db: AsyncSession, assignment_id: uuid.UUID) -> None:
    """End an assignment (U9): sets ``is_active=false`` and ``ended_at``."""
    assignment = await db.get(DoctorPatientAssignment, assignment_id)
    if assignment is None:
        raise NotFoundError("Resource not found.")
    if assignment.is_active:
        assignment.is_active = False
        assignment.ended_at = utcnow()
    await db.commit()


async def list_assignments(
    db: AsyncSession,
    *,
    doctor_id: uuid.UUID | None,
    patient_id: uuid.UUID | None,
    is_active: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[DoctorPatientAssignment], int]:
    """List assignments with filters and pagination (U8)."""
    conditions = []
    if doctor_id is not None:
        conditions.append(DoctorPatientAssignment.doctor_id == doctor_id)
    if patient_id is not None:
        conditions.append(DoctorPatientAssignment.patient_id == patient_id)
    if is_active is not None:
        conditions.append(DoctorPatientAssignment.is_active.is_(is_active))

    base = select(DoctorPatientAssignment)
    count_stmt = select(func.count()).select_from(DoctorPatientAssignment)
    if conditions:
        base = base.where(*conditions)
        count_stmt = count_stmt.where(*conditions)

    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(DoctorPatientAssignment.created_at).limit(limit).offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def list_assigned_patients(
    db: AsyncSession, doctor_id: uuid.UUID, *, q: str | None, limit: int, offset: int
) -> tuple[list[tuple[User, DoctorPatientAssignment]], int]:
    """List a doctor's assigned patients with assignment metadata (U10)."""
    conditions = [
        DoctorPatientAssignment.doctor_id == doctor_id,
        DoctorPatientAssignment.is_active.is_(True),
    ]
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            or_(
                func.lower(User.email).like(pattern),
                func.lower(User.full_name).like(pattern),
            )
        )

    count_stmt = (
        select(func.count())
        .select_from(DoctorPatientAssignment)
        .join(User, DoctorPatientAssignment.patient_id == User.id)
        .where(*conditions)
    )
    total = (await db.execute(count_stmt)).scalar_one()

    stmt = (
        select(User, DoctorPatientAssignment)
        .join(User, DoctorPatientAssignment.patient_id == User.id)
        .where(*conditions)
        .order_by(User.full_name)
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(stmt)).all()
    return [(row[0], row[1]) for row in rows], total


async def list_patient_doctors(db: AsyncSession, patient_id: uuid.UUID) -> list[User]:
    """List the doctors actively assigned to a patient (U11)."""
    stmt = (
        select(User)
        .join(DoctorPatientAssignment, DoctorPatientAssignment.doctor_id == User.id)
        .where(
            DoctorPatientAssignment.patient_id == patient_id,
            DoctorPatientAssignment.is_active.is_(True),
        )
        .order_by(User.full_name)
    )
    return list((await db.execute(stmt)).scalars().all())
