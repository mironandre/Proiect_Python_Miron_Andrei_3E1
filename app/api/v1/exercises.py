"""Exercise catalog routes (E1-E5)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.core.errors import ForbiddenError
from app.models.enums import BodyRegion, Laterality, UserRole
from app.schemas.common import Page
from app.schemas.exercise import ExerciseCreate, ExerciseRead, ExerciseUpdate
from app.services import exercise_service

router = APIRouter(tags=["exercises"])


def _require_exercise_author(user: CurrentUser) -> object:
    """Allow verified doctors and admins to create/modify exercises."""
    if user.role == UserRole.ADMIN:
        return user
    if user.role == UserRole.DOCTOR:
        if not user.is_verified:
            from app.core.errors import DoctorNotVerifiedError

            raise DoctorNotVerifiedError("Your doctor account is not verified.")
        return user
    raise ForbiddenError("You do not have access to this resource.")


ExerciseAuthor = Annotated[object, Depends(_require_exercise_author)]


@router.post("/exercises", response_model=ExerciseRead, status_code=status.HTTP_201_CREATED)
async def create_exercise(
    payload: ExerciseCreate, db: DbSession, author: ExerciseAuthor
) -> ExerciseRead:
    exercise = await exercise_service.create_exercise(db, author, payload)  # type: ignore[arg-type]
    return ExerciseRead.from_model(exercise)


@router.get("/exercises", response_model=Page[ExerciseRead])
async def list_exercises(
    db: DbSession,
    pagination: Pagination,
    current: CurrentUser,
    q: Annotated[str | None, Query()] = None,
    body_region: Annotated[BodyRegion | None, Query()] = None,
    laterality: Annotated[Laterality | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> Page[ExerciseRead]:
    exercises, total = await exercise_service.list_exercises(
        db,
        current,
        q=q,
        body_region=body_region,
        laterality=laterality,
        is_active=is_active,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return Page[ExerciseRead](
        items=[ExerciseRead.from_model(e) for e in exercises],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/exercises/{exercise_id}", response_model=ExerciseRead)
async def get_exercise(
    exercise_id: UUID, db: DbSession, current: CurrentUser
) -> ExerciseRead:
    exercise = await exercise_service.read_exercise(db, current, exercise_id)
    return ExerciseRead.from_model(exercise)


@router.patch("/exercises/{exercise_id}", response_model=ExerciseRead)
async def update_exercise(
    exercise_id: UUID, payload: ExerciseUpdate, db: DbSession, author: ExerciseAuthor
) -> ExerciseRead:
    exercise = await exercise_service.update_exercise(
        db, author, exercise_id, payload  # type: ignore[arg-type]
    )
    return ExerciseRead.from_model(exercise)


@router.delete("/exercises/{exercise_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exercise(
    exercise_id: UUID, db: DbSession, author: ExerciseAuthor
) -> None:
    await exercise_service.deactivate_exercise(db, author, exercise_id)  # type: ignore[arg-type]
