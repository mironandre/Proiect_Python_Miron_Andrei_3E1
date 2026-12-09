"""Session lifecycle and motion ingestion routes (S1-S6)."""

from __future__ import annotations

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import CurrentUser, DbSession, Pagination, require_roles
from app.core.config import get_settings
from app.models.enums import SessionStatus, UserRole
from app.schemas.common import Page
from app.schemas.motion import (
    BatchAck,
    FinalizeRequest,
    MotionBatch,
    SessionStart,
)
from app.schemas.plan import EffectiveTargets
from app.schemas.session import (
    SessionAnalysisRead,
    SessionRead,
    SessionStarted,
)
from app.services import motion_ingestion, session_service

router = APIRouter(prefix="/sessions", tags=["sessions"])

Patient = Annotated[object, Depends(require_roles(UserRole.PATIENT))]


@router.post("/start", response_model=SessionStarted, status_code=status.HTTP_201_CREATED)
async def start_session(
    payload: SessionStart, db: DbSession, patient: Patient
) -> SessionStarted:
    patient_user = patient  # type: ignore[assignment]
    session = await session_service.start_session(db, patient_user, payload)
    read = await session_service.build_session_read(db, session)
    effective = EffectiveTargets.model_validate(session.targets_snapshot)
    settings = get_settings()
    min_vis = session.targets_snapshot.get("min_visibility")
    if min_vis is None:
        min_vis = settings.MIN_LANDMARK_VISIBILITY
    return SessionStarted(
        session=read,
        effective_targets=effective,
        required_landmarks=effective.required_landmarks,
        min_visibility=min_vis,
        max_frames_per_batch=settings.MAX_FRAMES_PER_BATCH,
        next_batch_seq=0,
    )


@router.post(
    "/{session_id}/batches", response_model=BatchAck, status_code=status.HTTP_202_ACCEPTED
)
async def ingest_batch(
    session_id: UUID,
    batch: MotionBatch,
    request: Request,
    db: DbSession,
    patient: Patient,
) -> BatchAck:
    patient_user = patient  # type: ignore[assignment]
    session = await session_service.get_session_scoped(db, patient_user, session_id)
    raw_bytes = await request.body()
    raw_body = json.loads(raw_bytes) if raw_bytes else {}
    return await motion_ingestion.ingest_batch(
        db,
        session,
        batch,
        raw_body=raw_body,
        body_size=len(raw_bytes),
    )


@router.post("/{session_id}/finalize", response_model=SessionAnalysisRead)
async def finalize_session(
    session_id: UUID,
    db: DbSession,
    patient: Patient,
    payload: FinalizeRequest | None = None,
) -> SessionAnalysisRead:
    patient_user = patient  # type: ignore[assignment]
    body = payload or FinalizeRequest()
    session = await session_service.finalize_session(
        db,
        patient_user,
        session_id,
        patient_pain_level=body.patient_pain_level,
        patient_exertion=body.patient_exertion,
        patient_notes=body.patient_notes,
    )
    read = await session_service.build_session_read(db, session)
    return SessionAnalysisRead(session=read, repetitions=[], deviations=[])


@router.post("/{session_id}/abort", response_model=SessionRead)
async def abort_session(
    session_id: UUID, db: DbSession, patient: Patient
) -> SessionRead:
    patient_user = patient  # type: ignore[assignment]
    session = await session_service.abort_session(db, patient_user, session_id)
    return await session_service.build_session_read(db, session)


@router.get("", response_model=Page[SessionRead])
async def list_sessions(
    db: DbSession,
    pagination: Pagination,
    current: CurrentUser,
    patient_id: Annotated[UUID | None, Query()] = None,
    plan_id: Annotated[UUID | None, Query()] = None,
    exercise_id: Annotated[UUID | None, Query()] = None,
    status_filter: Annotated[SessionStatus | None, Query(alias="status")] = None,
) -> Page[SessionRead]:
    sessions, total = await session_service.list_sessions(
        db,
        current,
        patient_id=patient_id,
        plan_id=plan_id,
        exercise_id=exercise_id,
        status=status_filter,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    items = [await session_service.build_session_read(db, s) for s in sessions]
    return Page[SessionRead](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get("/{session_id}", response_model=SessionRead)
async def get_session(
    session_id: UUID, db: DbSession, current: CurrentUser
) -> SessionRead:
    session = await session_service.get_session_scoped(db, current, session_id)
    return await session_service.build_session_read(db, session)
