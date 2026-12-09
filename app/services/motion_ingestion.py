"""Motion batch ingestion: validation, ordering, idempotency, persistence (§5.4.2)."""

from __future__ import annotations

import gzip
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import (
    ConflictError,
    PayloadTooLargeError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.db.base import utcnow
from app.models.enums import LandmarkSource, SessionStatus
from app.models.session import ExerciseSession, SessionBatch
from app.schemas.motion import BatchAck, DroppedFrame, MotionBatch

logger = get_logger("motion")

_MAX_DETAILS = 50


def canonical_sha256(body: dict | list) -> str:
    """SHA-256 hex of the canonical (sorted-key) JSON of a request body."""
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _coordinate_ranges(source: LandmarkSource | str) -> tuple[float, float, float, float]:
    """Return (xy_min, xy_max, z_min, z_max) for a landmark source (§5.0.5)."""
    value = source.value if isinstance(source, LandmarkSource) else source
    if value == "image_normalized":
        return -1.0, 2.0, -5.0, 5.0
    return -5.0, 5.0, -5.0, 5.0


async def ingest_batch(
    db: AsyncSession,
    session: ExerciseSession,
    batch: MotionBatch,
    *,
    raw_body: dict,
    body_size: int,
) -> BatchAck:
    """Validate and persist a motion batch (the 11 checks of §5.4.2)."""
    settings = get_settings()

    # Check 1: session state (caller/ownership already checked by the router).
    if session.status != SessionStatus.IN_PROGRESS:
        raise ConflictError(
            "The session is not accepting motion data.",
            error_code="INVALID_SESSION_STATE",
        )

    # Check 2: body and frame-count limits.
    if body_size > settings.MAX_BODY_BYTES:
        raise PayloadTooLargeError("Request body too large.")
    if len(batch.frames) > settings.MAX_FRAMES_PER_BATCH:
        raise PayloadTooLargeError("Too many frames in the batch.")

    # Check 3: per-session frame limit.
    if session.frames_received + len(batch.frames) > settings.MAX_FRAMES_PER_SESSION:
        raise PayloadTooLargeError(
            "Session frame limit exceeded.",
            error_code="SESSION_FRAME_LIMIT_EXCEEDED",
        )

    # Check 4: coordinate ranges (structural types/finite done by Pydantic).
    _check_coordinate_ranges(batch, session.landmark_source)

    # Check 5: batch sequence / idempotency.
    expected = session.last_batch_seq + 1
    content_hash = canonical_sha256(raw_body)
    if batch.batch_seq <= session.last_batch_seq:
        existing = await _find_batch(db, session.id, batch.batch_seq)
        if existing is not None and existing.content_sha256 == content_hash:
            return _duplicate_ack(session, existing)
        raise ConflictError(
            "A different batch was already submitted with this sequence.",
            error_code="BATCH_CONFLICT",
        )
    if batch.batch_seq != expected:
        raise ConflictError(
            "Unexpected batch sequence number.",
            error_code="BATCH_SEQUENCE_ERROR",
            details={"expected_batch_seq": expected},
        )

    # Check 6: required joints present in every frame.
    required = set(session.targets_snapshot.get("required_landmarks", []))
    problems = []
    for frame in batch.frames:
        missing = sorted(required - set(frame.landmarks.keys()))
        if missing:
            problems.append(
                {"frame_index": frame.frame_index, "missing_landmarks": missing}
            )
    if problems:
        raise ValidationAppError(
            "Motion validation failed: missing required landmarks.",
            details=problems[:_MAX_DETAILS],
            error_code="MOTION_VALIDATION_FAILED",
        )

    # Check 7: ordering (stable sort, drop duplicates/out-of-order).
    indexed = list(enumerate(batch.frames))
    indexed.sort(key=lambda pair: (pair[1].timestamp_ms, pair[1].frame_index))
    accepted = []
    dropped: list[DroppedFrame] = []
    prev_ts = session.last_timestamp_ms
    for _, frame in indexed:
        ts = frame.timestamp_ms
        if prev_ts is not None and ts == prev_ts:
            dropped.append(
                DroppedFrame(
                    frame_index=frame.frame_index,
                    timestamp_ms=ts,
                    reason="duplicate_timestamp",
                )
            )
            continue
        if prev_ts is not None and ts < prev_ts:
            dropped.append(
                DroppedFrame(
                    frame_index=frame.frame_index,
                    timestamp_ms=ts,
                    reason="out_of_order",
                )
            )
            continue
        accepted.append(frame)
        prev_ts = ts

    # Check 8: drop ratio.
    received = len(batch.frames)
    if received and len(dropped) / received > settings.BATCH_MAX_DROP_RATIO:
        raise ValidationAppError(
            "Too many dropped frames in the batch.",
            details={"reason": "TOO_MANY_DROPPED_FRAMES"},
            error_code="MOTION_VALIDATION_FAILED",
        )
    if not accepted:
        raise ValidationAppError(
            "No frame survived validation.",
            details={"reason": "TOO_MANY_DROPPED_FRAMES"},
            error_code="MOTION_VALIDATION_FAILED",
        )

    # Check 9: confidence (low-confidence frames accepted and counted).
    min_vis = session.targets_snapshot.get("min_visibility")
    if min_vis is None:
        min_vis = settings.MIN_LANDMARK_VISIBILITY
    low_conf = 0
    for frame in accepted:
        if any(
            frame.landmarks[name].visibility < min_vis
            for name in required
            if name in frame.landmarks
        ):
            low_conf += 1

    # Check 10: gaps.
    gap_warnings: list[dict] = []
    prev = session.last_timestamp_ms
    for frame in accepted:
        if prev is not None:
            gap = frame.timestamp_ms - prev
            if gap > settings.MAX_GAP_MS:
                gap_warnings.append(
                    {"after_timestamp_ms": prev, "gap_ms": gap}
                )
        prev = frame.timestamp_ms

    # Check 11: persist.
    canonical_frames = [
        {
            "frame_index": f.frame_index,
            "timestamp_ms": f.timestamp_ms,
            "landmarks": {
                name: lm.model_dump() for name, lm in f.landmarks.items()
            },
        }
        for f in accepted
    ]
    payload_gz = gzip.compress(
        json.dumps(canonical_frames, separators=(",", ":")).encode("utf-8")
    )
    first_ts = accepted[0].timestamp_ms
    last_ts = accepted[-1].timestamp_ms

    db_batch = SessionBatch(
        session_id=session.id,
        batch_seq=batch.batch_seq,
        frame_count=len(accepted),
        first_timestamp_ms=first_ts,
        last_timestamp_ms=last_ts,
        content_sha256=content_hash,
        payload_gz=payload_gz,
    )
    db.add(db_batch)

    session.frames_received += len(accepted)
    session.last_batch_seq = batch.batch_seq
    if session.first_timestamp_ms is None:
        session.first_timestamp_ms = first_ts
    session.last_timestamp_ms = last_ts
    session.last_batch_at = utcnow()

    await db.commit()
    logger.info(
        "session.batch.accepted",
        session_id=str(session.id),
        batch_seq=batch.batch_seq,
        accepted=len(accepted),
        dropped=len(dropped),
    )

    return BatchAck(
        session_id=session.id,
        batch_seq=batch.batch_seq,
        accepted_frames=len(accepted),
        dropped_frames=dropped,
        low_confidence_frames=low_conf,
        gap_warnings=gap_warnings,
        total_frames=session.frames_received,
        last_timestamp_ms=last_ts,
        duplicate_batch=False,
        warnings=[],
    )


def _check_coordinate_ranges(
    batch: MotionBatch, source: LandmarkSource | str
) -> None:
    xy_min, xy_max, z_min, z_max = _coordinate_ranges(source)
    problems = []
    for frame in batch.frames:
        for name, lm in frame.landmarks.items():
            if not (xy_min <= lm.x <= xy_max and xy_min <= lm.y <= xy_max):
                problems.append(
                    {"frame_index": frame.frame_index, "landmark": name, "field": "xy"}
                )
            elif not (z_min <= lm.z <= z_max):
                problems.append(
                    {"frame_index": frame.frame_index, "landmark": name, "field": "z"}
                )
    if problems:
        raise ValidationAppError(
            "Landmark coordinate out of range.",
            details=problems[:_MAX_DETAILS],
        )


async def _find_batch(
    db: AsyncSession, session_id, batch_seq: int
) -> SessionBatch | None:
    row = await db.execute(
        select(SessionBatch).where(
            SessionBatch.session_id == session_id,
            SessionBatch.batch_seq == batch_seq,
        )
    )
    return row.scalar_one_or_none()


def _duplicate_ack(session: ExerciseSession, existing: SessionBatch) -> BatchAck:
    return BatchAck(
        session_id=session.id,
        batch_seq=existing.batch_seq,
        accepted_frames=existing.frame_count,
        dropped_frames=[],
        low_confidence_frames=0,
        gap_warnings=[],
        total_frames=session.frames_received,
        last_timestamp_ms=existing.last_timestamp_ms,
        duplicate_batch=True,
        warnings=[],
    )
