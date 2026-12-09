"""Session lifecycle orchestration: start, abort, finalize, lazy sweep (§5.4)."""

from __future__ import annotations

import gzip
import json
import uuid
from datetime import timedelta
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.db.base import utcnow
from app.models.enums import (
    AnalysisStatus,
    ReviewStatus,
    SessionStatus,
    UserRole,
)
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.session import ExerciseSession, SessionBatch
from app.models.user import User
from app.schemas.motion import SessionStart
from app.services import plan_service, preprocessing
from app.services.preprocessing import (
    DataQualityError,
    PreparedSeries,
    PreprocessConfig,
    quality_to_dict,
)

logger = get_logger("session")

_FINALIZING_STALE_MINUTES = 5


class AnalysisResultLike(Protocol):
    summary: dict
    repetitions: list
    deviations: list
    traces: dict


class AnalysisRunner(Protocol):
    """Runs the biomechanical analysis on a prepared series. Phase 4 swaps this."""

    def run(self, series: PreparedSeries, targets: dict) -> AnalysisResultLike | None:
        ...


class NoOpAnalysisRunner:
    """Phase 3 default: performs no analysis."""

    def run(self, series: PreparedSeries, targets: dict):  # noqa: D401
        return None


_analysis_runner: AnalysisRunner = NoOpAnalysisRunner()


def set_analysis_runner(runner: AnalysisRunner) -> None:
    """Install the analysis runner (Phase 4 replaces the no-op default)."""
    global _analysis_runner
    _analysis_runner = runner


def _preprocess_config() -> PreprocessConfig:
    s = get_settings()
    return PreprocessConfig(
        target_fs_hz=float(s.TARGET_FS_HZ),
        max_gap_ms=float(s.MAX_GAP_MS),
        min_effective_fps=float(s.MIN_EFFECTIVE_FPS),
        min_usable_frames=int(s.MIN_USABLE_FRAMES),
        quality_warning_ratio=float(s.QUALITY_WARNING_RATIO),
        max_low_confidence_ratio=float(s.MAX_LOW_CONFIDENCE_RATIO),
        min_visibility=float(s.MIN_LANDMARK_VISIBILITY),
    )


# --- scope helpers ---------------------------------------------------------


async def get_session_scoped(
    db: AsyncSession, actor: User, session_id: uuid.UUID
) -> ExerciseSession:
    """Load a session respecting role scope (out-of-scope ⇒ 404)."""
    session = await db.get(ExerciseSession, session_id)
    if session is None:
        raise NotFoundError("Resource not found.")
    if actor.role == UserRole.PATIENT:
        if session.patient_id != actor.id:
            raise NotFoundError("Resource not found.")
    elif actor.role == UserRole.DOCTOR:
        from app.services import user_service

        await user_service.assert_doctor_patient_access(
            db, actor.id, session.patient_id
        )
    return session


async def _own_session(
    db: AsyncSession, patient: User, session_id: uuid.UUID
) -> ExerciseSession:
    session = await db.get(ExerciseSession, session_id)
    if session is None or session.patient_id != patient.id:
        raise NotFoundError("Resource not found.")
    return session


# --- lazy sweep ------------------------------------------------------------


async def sweep_stale_sessions(db: AsyncSession, patient_id: uuid.UUID) -> None:
    """Abort idle in_progress sessions and fail stale finalizing ones (§5.4.1)."""
    settings = get_settings()
    now = utcnow()
    idle_cutoff = now - timedelta(minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES)
    finalizing_cutoff = now - timedelta(minutes=_FINALIZING_STALE_MINUTES)

    rows = await db.execute(
        select(ExerciseSession).where(
            ExerciseSession.patient_id == patient_id,
            ExerciseSession.status.in_(
                [SessionStatus.IN_PROGRESS, SessionStatus.FINALIZING]
            ),
        )
    )
    changed = False
    for session in rows.scalars().all():
        reference = session.last_batch_at or session.started_at
        if session.status == SessionStatus.IN_PROGRESS and reference < idle_cutoff:
            session.status = SessionStatus.ABORTED
            session.finalized_at = now
            changed = True
        elif session.status == SessionStatus.FINALIZING and reference < finalizing_cutoff:
            session.status = SessionStatus.FAILED
            session.analysis_status = AnalysisStatus.FAILED
            session.analysis_error = "finalizing timed out"
            session.finalized_at = now
            changed = True
    if changed:
        await db.commit()


# --- start -----------------------------------------------------------------


async def start_session(
    db: AsyncSession, patient: User, payload: SessionStart
) -> ExerciseSession:
    """Start a session (S1 / §5.4.1)."""
    await sweep_stale_sessions(db, patient.id)

    plan = await db.get(RehabilitationPlan, payload.plan_id)
    if plan is None or plan.patient_id != patient.id:
        raise NotFoundError("Resource not found.")
    if not plan_service.plan_is_startable(plan):
        raise ConflictError("The plan is not active today.", error_code="PLAN_NOT_ACTIVE")

    row = await db.execute(
        select(PlanExercise).where(
            PlanExercise.plan_id == plan.id,
            PlanExercise.exercise_id == payload.exercise_id,
        )
    )
    plan_exercise = row.scalar_one_or_none()
    if plan_exercise is None:
        raise NotFoundError("Resource not found.")

    exercise = await db.get(Exercise, payload.exercise_id)
    if exercise is None:
        raise NotFoundError("Resource not found.")
    if not exercise.is_active:
        raise ConflictError(
            "The exercise is deactivated.", error_code="EXERCISE_INACTIVE"
        )

    existing = await db.execute(
        select(ExerciseSession.id).where(
            ExerciseSession.patient_id == patient.id,
            ExerciseSession.status == SessionStatus.IN_PROGRESS,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ConflictError(
            "A session is already in progress.",
            error_code="SESSION_ALREADY_IN_PROGRESS",
        )

    effective = plan_service.resolve_effective_targets(plan_exercise, exercise)
    snapshot = effective.model_dump(mode="json")

    session = ExerciseSession(
        patient_id=patient.id,
        plan_id=plan.id,
        exercise_id=exercise.id,
        plan_exercise_id=plan_exercise.id,
        status=SessionStatus.IN_PROGRESS,
        review_status=ReviewStatus.NOT_APPLICABLE,
        analysis_status=AnalysisStatus.NOT_RUN,
        coordinate_space=payload.coordinate_space,
        landmark_source=payload.landmark_source,
        video_width_px=payload.video_width_px,
        video_height_px=payload.video_height_px,
        device_fps=payload.device_fps,
        client_info=payload.client_info,
        targets_snapshot=snapshot,
        started_at=utcnow(),
        frames_received=0,
        last_batch_seq=-1,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    logger.info("session.started", session_id=str(session.id))
    return session


# --- abort -----------------------------------------------------------------


async def abort_session(
    db: AsyncSession, patient: User, session_id: uuid.UUID
) -> ExerciseSession:
    """Abort an in_progress session (S4)."""
    session = await _own_session(db, patient, session_id)
    if session.status != SessionStatus.IN_PROGRESS:
        raise ConflictError(
            "The session cannot be aborted.", error_code="INVALID_SESSION_STATE"
        )
    session.status = SessionStatus.ABORTED
    session.finalized_at = utcnow()
    await db.commit()
    await db.refresh(session)
    return session


# --- finalize --------------------------------------------------------------


async def finalize_session(
    db: AsyncSession,
    patient: User,
    session_id: uuid.UUID,
    *,
    patient_pain_level: int | None = None,
    patient_exertion: int | None = None,
    patient_notes: str | None = None,
) -> ExerciseSession:
    """Finalize a session through preprocessing (S3 / §5.4.3 steps 1-3)."""
    session = await _own_session(db, patient, session_id)

    # Step 1: compare-and-set in_progress -> finalizing.
    result = await db.execute(
        update(ExerciseSession)
        .where(
            ExerciseSession.id == session.id,
            ExerciseSession.status == SessionStatus.IN_PROGRESS,
        )
        .values(
            status=SessionStatus.FINALIZING,
            patient_pain_level=patient_pain_level,
            patient_exertion=patient_exertion,
            patient_notes=patient_notes,
        )
    )
    if result.rowcount == 0:
        raise ConflictError(
            "The session cannot be finalized.", error_code="INVALID_SESSION_STATE"
        )
    await db.commit()
    await db.refresh(session)

    # Step 2: load and decompress batches.
    frames = await _load_frames(db, session.id)
    if not frames:
        await _mark_failed(db, session, "INSUFFICIENT_DATA_QUALITY")
        raise ValidationAppError(
            "Insufficient data quality.",
            error_code="INSUFFICIENT_DATA_QUALITY",
            details={"reason": "NO_FRAMES"},
        )

    required = session.targets_snapshot.get("required_landmarks", [])
    meta = {
        "coordinate_space": session.coordinate_space.value,
        "landmark_source": session.landmark_source.value,
        "video_width_px": session.video_width_px,
        "video_height_px": session.video_height_px,
        "device_fps": session.device_fps,
    }
    cfg = _preprocess_config()

    # Step 3: preprocessing in a worker thread (pure, CPU-bound).
    try:
        series = await run_in_threadpool(
            preprocessing.preprocess, frames, meta, required, cfg
        )
    except DataQualityError as exc:
        details = quality_to_dict(exc.quality) if exc.quality else {"reason": exc.reason}
        await _mark_failed(db, session, exc.reason)
        raise ValidationAppError(
            "Insufficient data quality.",
            error_code="INSUFFICIENT_DATA_QUALITY",
            details=details,
        ) from exc

    session.quality = quality_to_dict(series.quality)
    session.duration_ms = series.quality.duration_ms
    session.effective_fps = series.quality.effective_fps
    session.finalized_at = utcnow()

    # Step 4+: analysis (no-op in Phase 3; Phase 4 installs the real runner).
    analysis = await _run_analysis(series, session.targets_snapshot)
    if analysis is None:
        session.status = SessionStatus.COMPLETED
        session.analysis_status = AnalysisStatus.NOT_RUN
        session.review_status = ReviewStatus.NOT_APPLICABLE
    else:
        _persist_analysis(session, analysis)

    await db.commit()
    await db.refresh(session)
    return session


async def _run_analysis(series: PreparedSeries, targets: dict):
    try:
        return await run_in_threadpool(_analysis_runner.run, series, targets)
    except Exception as exc:  # pragma: no cover - exercised in Phase 4
        logger.error("analysis.run.failed", error=str(exc))
        raise AppError(
            "Analysis failed.", status_code=500, error_code="ANALYSIS_FAILED"
        ) from exc


def _persist_analysis(session: ExerciseSession, analysis) -> None:  # pragma: no cover
    # Placeholder: Phase 4 fills summary columns, reps and deviations here.
    session.status = SessionStatus.COMPLETED
    session.analysis_status = AnalysisStatus.SUCCEEDED
    session.review_status = ReviewStatus.PENDING


async def _mark_failed(db: AsyncSession, session: ExerciseSession, reason: str) -> None:
    session.status = SessionStatus.FAILED
    session.analysis_status = AnalysisStatus.FAILED
    session.analysis_error = reason
    session.finalized_at = utcnow()
    await db.commit()


async def _load_frames(db: AsyncSession, session_id: uuid.UUID) -> list[dict]:
    rows = await db.execute(
        select(SessionBatch)
        .where(SessionBatch.session_id == session_id)
        .order_by(SessionBatch.batch_seq)
    )
    frames: list[dict] = []
    for batch in rows.scalars().all():
        if batch.payload_gz is None:
            continue
        decoded = json.loads(gzip.decompress(batch.payload_gz).decode("utf-8"))
        frames.extend(decoded)
    return frames


# --- read view -------------------------------------------------------------


async def build_session_read(db: AsyncSession, session: ExerciseSession):
    """Assemble a :class:`SessionRead` from the session row and its snapshot."""
    from app.schemas.plan import EffectiveTargets
    from app.schemas.session import (
        PatientReported,
        QualityReport,
        SessionRead,
    )

    exercise = await db.get(Exercise, session.exercise_id)
    targets = EffectiveTargets.model_validate(session.targets_snapshot)
    quality = (
        QualityReport.model_validate(session.quality)
        if session.quality is not None
        else None
    )
    return SessionRead(
        id=session.id,
        patient_id=session.patient_id,
        plan_id=session.plan_id,
        exercise_id=session.exercise_id,
        exercise_name=exercise.name if exercise else "",
        status=session.status,
        review_status=session.review_status,
        analysis_status=session.analysis_status,
        coordinate_space=session.coordinate_space.value,
        device_fps=session.device_fps,
        started_at=session.started_at,
        finalized_at=session.finalized_at,
        reviewed_at=session.reviewed_at,
        frames_received=session.frames_received,
        duration_ms=session.duration_ms,
        effective_fps=session.effective_fps,
        quality=quality,
        targets=targets,
        summary=None,
        patient_reported=PatientReported(
            pain_level=session.patient_pain_level,
            exertion=session.patient_exertion,
            notes=session.patient_notes,
        ),
        analysis_version=session.analysis_version,
        analysis_error=session.analysis_error,
    )


async def list_sessions(
    db: AsyncSession,
    actor: User,
    *,
    patient_id: uuid.UUID | None,
    plan_id: uuid.UUID | None,
    exercise_id: uuid.UUID | None,
    status: SessionStatus | None,
    limit: int,
    offset: int,
) -> tuple[list[ExerciseSession], int]:
    """List sessions scoped to the caller (S5)."""
    from sqlalchemy import func

    from app.services import user_service

    conditions = []
    if actor.role == UserRole.PATIENT:
        conditions.append(ExerciseSession.patient_id == actor.id)
    elif actor.role == UserRole.DOCTOR:
        assigned = await user_service.list_assigned_patient_ids(db, actor.id)
        if not assigned:
            return [], 0
        conditions.append(ExerciseSession.patient_id.in_(assigned))
        if patient_id is not None:
            conditions.append(ExerciseSession.patient_id == patient_id)
        if status is None:
            status = SessionStatus.COMPLETED
    else:  # admin
        if patient_id is not None:
            conditions.append(ExerciseSession.patient_id == patient_id)
    if plan_id is not None:
        conditions.append(ExerciseSession.plan_id == plan_id)
    if exercise_id is not None:
        conditions.append(ExerciseSession.exercise_id == exercise_id)
    if status is not None:
        conditions.append(ExerciseSession.status == status)

    base = select(ExerciseSession).where(*conditions)
    count_stmt = (
        select(func.count()).select_from(ExerciseSession).where(*conditions)
    )
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(ExerciseSession.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows), total
