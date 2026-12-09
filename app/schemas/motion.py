"""Motion ingestion schemas and validators (§5.0.5)."""

from __future__ import annotations

import math
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.utils.landmarks import LANDMARK_INDEX, LANDMARK_NAMES


class SessionStart(BaseModel):
    plan_id: UUID
    exercise_id: UUID
    coordinate_space: Literal["2D", "3D"]
    device_fps: float = Field(ge=5, le=120)
    landmark_source: Literal["image_normalized", "world_meters"] = "image_normalized"
    video_width_px: int | None = Field(default=None, gt=0)
    video_height_px: int | None = Field(default=None, gt=0)
    client_info: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _check_video_dims(self) -> SessionStart:
        if self.landmark_source == "image_normalized":
            if self.video_width_px is None or self.video_height_px is None:
                raise ValueError(
                    "video_width_px and video_height_px are required for "
                    "image_normalized sessions."
                )
        return self


def _finite(value: float, field: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number.")
    return value


class Landmark(BaseModel):
    x: float
    y: float
    z: float = 0.0
    visibility: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("x", "y", "z")
    @classmethod
    def _check_finite(cls, value: float) -> float:
        return _finite(value, "coordinate")


class Frame(BaseModel):
    frame_index: int = Field(ge=0)
    timestamp_ms: float = Field(ge=0)
    landmarks: dict[str, Landmark]

    @field_validator("timestamp_ms")
    @classmethod
    def _finite_ts(cls, value: float) -> float:
        return _finite(value, "timestamp_ms")

    @model_validator(mode="before")
    @classmethod
    def _normalise_landmarks(cls, data: Any) -> Any:
        """Normalise landmarks (list of 33 or index/name dict) into a name dict."""
        if not isinstance(data, dict):
            return data
        landmarks = data.get("landmarks")
        if landmarks is None:
            return data
        if isinstance(landmarks, list):
            if len(landmarks) != 33:
                raise ValueError("A landmark list must contain exactly 33 items.")
            data = dict(data)
            data["landmarks"] = {
                LANDMARK_NAMES[i]: lm for i, lm in enumerate(landmarks)
            }
            return data
        if isinstance(landmarks, dict):
            canonical: dict[str, Any] = {}
            for key, value in landmarks.items():
                name = _canonical_landmark_key(key)
                canonical[name] = value
            data = dict(data)
            data["landmarks"] = canonical
            return data
        return data


def _canonical_landmark_key(key: str) -> str:
    """Resolve a landmark key (MediaPipe name or stringified index) to a name."""
    if key in LANDMARK_INDEX:
        return key
    if key.isdigit():
        idx = int(key)
        if 0 <= idx < len(LANDMARK_NAMES):
            return LANDMARK_NAMES[idx]
    raise ValueError(f"Unknown landmark key: {key!r}.")


class MotionBatch(BaseModel):
    batch_seq: int = Field(ge=0)
    frames: list[Frame] = Field(min_length=1)


class DroppedFrame(BaseModel):
    frame_index: int
    timestamp_ms: float
    reason: Literal["duplicate_timestamp", "out_of_order"]


class BatchAck(BaseModel):
    session_id: UUID
    batch_seq: int
    accepted_frames: int
    dropped_frames: list[DroppedFrame]
    low_confidence_frames: int
    gap_warnings: list[dict]
    total_frames: int
    last_timestamp_ms: float
    duplicate_batch: bool
    warnings: list[str]


class FinalizeRequest(BaseModel):
    patient_pain_level: int | None = Field(default=None, ge=0, le=10)
    patient_exertion: int | None = Field(default=None, ge=0, le=10)
    patient_notes: str | None = Field(default=None, max_length=1000)
