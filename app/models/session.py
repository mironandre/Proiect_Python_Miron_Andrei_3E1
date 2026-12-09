"""Exercise session and raw batch models (§4.4.7-4.4.8)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, JSONType, TimestampMixin, UTCDateTime, UUIDPKMixin
from app.models.enums import (
    AnalysisStatus,
    CoordinateSpace,
    LandmarkSource,
    ReviewStatus,
    SessionStatus,
)


class ExerciseSession(UUIDPKMixin, TimestampMixin, Base):
    """A motion-capture session for one plan exercise (= ``session_id``)."""

    __tablename__ = "exercise_sessions"

    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rehabilitation_plans.id", ondelete="RESTRICT"), nullable=False
    )
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("exercises.id", ondelete="RESTRICT"), nullable=False
    )
    plan_exercise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plan_exercises.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus, native_enum=False, create_constraint=True, length=12),
        nullable=False,
    )
    review_status: Mapped[ReviewStatus] = mapped_column(
        SAEnum(ReviewStatus, native_enum=False, create_constraint=True, length=14),
        nullable=False,
        default=ReviewStatus.NOT_APPLICABLE,
    )
    analysis_status: Mapped[AnalysisStatus] = mapped_column(
        SAEnum(AnalysisStatus, native_enum=False, create_constraint=True, length=10),
        nullable=False,
        default=AnalysisStatus.NOT_RUN,
    )
    analysis_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    analysis_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    coordinate_space: Mapped[CoordinateSpace] = mapped_column(
        SAEnum(CoordinateSpace, native_enum=False, create_constraint=True, length=10),
        nullable=False,
    )
    landmark_source: Mapped[LandmarkSource] = mapped_column(
        SAEnum(LandmarkSource, native_enum=False, create_constraint=True, length=20),
        nullable=False,
    )
    video_width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    video_height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    device_fps: Mapped[float] = mapped_column(Float, nullable=False)
    client_info: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    targets_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_batch_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    frames_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_batch_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=-1)
    first_timestamp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_timestamp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    effective_fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)

    total_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    valid_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invalid_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    valid_rep_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    rom_min_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    rom_max_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    rom_p2p_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_peak_angle_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_rep_rom_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_rom_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_rep_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_peak_angular_velocity_deg_s: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    symmetry_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_overall: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_valid_reps: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_rom: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_symmetry: Mapped[float | None] = mapped_column(Float, nullable=True)
    posture_penalty: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_band: Mapped[str | None] = mapped_column(String(10), nullable=True)
    deviation_count_low: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deviation_count_medium: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    deviation_count_high: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    has_high_severity: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    patient_pain_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    patient_exertion: Mapped[int | None] = mapped_column(Integer, nullable=True)
    patient_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_sessions_patient_status", "patient_id", "status"),
        Index("ix_sessions_patient_finalized", "patient_id", "finalized_at"),
        Index("ix_sessions_plan", "plan_id"),
        Index("ix_sessions_exercise", "exercise_id"),
        Index("ix_sessions_review", "review_status", "finalized_at"),
        Index("ix_sessions_high", "has_high_severity"),
    )


class SessionBatch(UUIDPKMixin, CreatedAtMixin, Base):
    """A validated batch of accepted motion frames (gzip JSON payload)."""

    __tablename__ = "session_batches"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"), nullable=False
    )
    batch_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    first_timestamp_ms: Mapped[float] = mapped_column(Float, nullable=False)
    last_timestamp_ms: Mapped[float] = mapped_column(Float, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_gz: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    __table_args__ = (
        UniqueConstraint("session_id", "batch_seq", name="uq_session_batch_seq"),
    )
