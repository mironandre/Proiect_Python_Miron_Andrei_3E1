"""Session read and analysis schemas (§5.0.6).

Phase 3 populates the lifecycle and quality fields; the analysis summary,
repetitions and deviations are filled in from Phase 4 onwards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import AnalysisStatus, ReviewStatus, SessionStatus
from app.schemas.plan import EffectiveTargets


class QualityReport(BaseModel):
    n_input_frames: int
    n_dropped_duplicate: int
    n_dropped_out_of_order: int
    n_low_confidence_frames: int
    low_confidence_ratio: float
    n_gaps: int
    max_gap_ms: float
    masked_ratio: float
    effective_fps: float
    duration_ms: int
    usable_frames: int
    warnings: list[str]


class PatientReported(BaseModel):
    pain_level: int | None = None
    exertion: int | None = None
    notes: str | None = None


class SessionSummary(BaseModel):
    total_reps: int
    valid_reps: int
    invalid_reps: int
    expected_reps: int
    completion_ratio: float
    valid_rep_ratio: float
    rom: dict[str, float]
    mean_rep_duration_ms: float | None
    mean_peak_angular_velocity_deg_s: float | None
    symmetry_index: float | None
    deviation_counts: dict[str, int]
    has_high_severity: bool
    scores: dict[str, Any]
    warnings: list[str]


class SessionRead(BaseModel):
    id: UUID
    patient_id: UUID
    plan_id: UUID
    exercise_id: UUID
    exercise_name: str
    status: SessionStatus
    review_status: ReviewStatus
    analysis_status: AnalysisStatus
    coordinate_space: str
    device_fps: float
    started_at: datetime
    finalized_at: datetime | None
    reviewed_at: datetime | None
    frames_received: int
    duration_ms: int | None
    effective_fps: float | None
    quality: QualityReport | None
    targets: EffectiveTargets
    summary: SessionSummary | None
    patient_reported: PatientReported
    analysis_version: str | None
    analysis_error: str | None


class SessionStarted(BaseModel):
    session: SessionRead
    effective_targets: EffectiveTargets
    required_landmarks: list[str]
    min_visibility: float
    max_frames_per_batch: int
    next_batch_seq: int


class RepetitionRead(BaseModel):
    rep_index: int
    set_index: int
    start_ms: int
    peak_ms: int
    end_ms: int
    duration_ms: int
    start_angle_deg: float
    peak_angle_deg: float
    end_angle_deg: float
    rom_deg: float
    peak_error_deg: float
    max_angular_velocity_deg_s: float
    mean_angular_velocity_deg_s: float
    symmetry_score: float | None
    secondary_metrics: dict | None
    masked_fraction: float
    is_valid: bool
    invalid_reasons: list[str]


class DeviationRead(BaseModel):
    id: UUID
    rep_index: int | None
    deviation_type: str
    severity: str
    joint: str
    side: str | None
    start_ms: int
    end_ms: int
    measured_value: float
    expected_value: float
    unit: str
    description: str


class SessionAnalysisRead(BaseModel):
    session: SessionRead
    repetitions: list[RepetitionRead]
    deviations: list[DeviationRead]
