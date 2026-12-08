"""String enumerations used across the domain (§4.2)."""

from __future__ import annotations

from enum import Enum


class UserRole(str, Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"


class PlanStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class SessionStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class ReviewStatus(str, Enum):
    NOT_APPLICABLE = "not_applicable"
    PENDING = "pending"
    REVIEWED = "reviewed"


class AnalysisStatus(str, Enum):
    NOT_RUN = "not_run"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class CoordinateSpace(str, Enum):
    TWO_D = "2D"
    THREE_D = "3D"


class LandmarkSource(str, Enum):
    IMAGE_NORMALIZED = "image_normalized"
    WORLD_METERS = "world_meters"


class Laterality(str, Enum):
    LEFT = "left"
    RIGHT = "right"
    BILATERAL = "bilateral"


class PeakDirection(str, Enum):
    INCREASE = "increase"
    DECREASE = "decrease"


class CameraView(str, Enum):
    FRONTAL = "frontal"
    SAGITTAL = "sagittal"
    ANY = "any"


class BodyRegion(str, Enum):
    SHOULDER = "shoulder"
    ELBOW = "elbow"
    WRIST = "wrist"
    HIP = "hip"
    KNEE = "knee"
    ANKLE = "ankle"
    SPINE = "spine"
    FULL_BODY = "full_body"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class DeviationType(str, Enum):
    TRUNK_LATERAL_LEAN = "trunk_lateral_lean"
    TRUNK_FORWARD_LEAN = "trunk_forward_lean"
    HIP_DROP = "hip_drop"
    SHOULDER_HIKE = "shoulder_hike"
    KNEE_VALGUS = "knee_valgus"
    BILATERAL_ASYMMETRY = "bilateral_asymmetry"
    INSUFFICIENT_ROM = "insufficient_rom"
    ROM_EXCEEDED = "rom_exceeded"
    RUSHED_CADENCE = "rushed_cadence"
    SLOW_CADENCE = "slow_cadence"


class RepInvalidReason(str, Enum):
    ROM_INSUFFICIENT = "ROM_INSUFFICIENT"
    ROM_EXCEEDED = "ROM_EXCEEDED"
    TOO_FAST = "TOO_FAST"
    TOO_SLOW = "TOO_SLOW"
    COMPENSATION_HIGH = "COMPENSATION_HIGH"
    TRACKING_LOSS = "TRACKING_LOSS"
    INCOMPLETE_REP = "INCOMPLETE_REP"


class EffortAssessment(str, Enum):
    TOO_LOW = "too_low"
    APPROPRIATE = "appropriate"
    TOO_HIGH = "too_high"


class NotificationType(str, Enum):
    SESSION_COMPLETED = "session_completed"
    FEEDBACK_RECEIVED = "feedback_received"
    PLAN_CREATED = "plan_created"
    PLAN_UPDATED = "plan_updated"
    ASSIGNMENT_CREATED = "assignment_created"
    DOCTOR_VERIFIED = "doctor_verified"


class NotificationSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


COMPENSATION_TYPES = {
    DeviationType.TRUNK_LATERAL_LEAN,
    DeviationType.TRUNK_FORWARD_LEAN,
    DeviationType.HIP_DROP,
    DeviationType.SHOULDER_HIKE,
    DeviationType.KNEE_VALGUS,
    DeviationType.BILATERAL_ASYMMETRY,
}
