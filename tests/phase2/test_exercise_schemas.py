"""Exercise schema validators and required_landmarks derivation (§5.0.4, §6.1.3)."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from app.schemas.exercise import ExerciseCreate
from app.utils.landmarks import derive_required_landmarks
from tests.factories import _DEFAULT_EXERCISE

KNEE_SPEC = {
    "code": "knee_flexion_squat",
    "laterality": "bilateral",
    "primary_angle": {
        "name": "knee_flexion",
        "landmarks": ["left_hip", "left_knee", "left_ankle"],
        "requires_3d": False,
    },
    "secondary_angles": [],
    "peak_direction": "decrease",
    "min_angle": 90,
    "max_angle": 170,
    "tolerance": 10,
    "compensation_rules": [
        {"code": "knee_valgus", "threshold_deg": 10, "min_duration_ms": 300},
        {"code": "hip_drop", "threshold_deg": 6, "min_duration_ms": 300},
        {"code": "trunk_lateral_lean", "threshold_deg": 10, "min_duration_ms": 300},
        {"code": "trunk_forward_lean", "threshold_deg": 35, "min_duration_ms": 400},
        {"code": "bilateral_asymmetry", "threshold_deg": 12, "min_duration_ms": 300},
    ],
}


def _spec(**overrides):
    spec = copy.deepcopy(_DEFAULT_EXERCISE)
    spec.update(overrides)
    return spec


def test_valid_exercise_accepted():
    ExerciseCreate.model_validate(_spec())


def test_angle_ordering_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(_spec(min_angle=150, max_angle=20))


def test_tolerance_too_large_rejected():
    # tolerance must be <= (max - min) / 2 = 65 here.
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(_spec(tolerance=80))


def test_duration_ordering_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            _spec(min_rep_duration_ms=4000, target_rep_duration_ms=3000)
        )


def test_non_left_landmark_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            _spec(
                primary_angle={
                    "name": "x",
                    "landmarks": ["right_hip", "left_shoulder", "left_elbow"],
                }
            )
        )


def test_non_distinct_landmarks_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            _spec(
                primary_angle={
                    "name": "x",
                    "landmarks": ["left_hip", "left_hip", "left_elbow"],
                }
            )
        )


def test_duplicate_rule_codes_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            _spec(
                compensation_rules=[
                    {"code": "shoulder_hike", "threshold_deg": 8},
                    {"code": "shoulder_hike", "threshold_deg": 9},
                ]
            )
        )


def test_bilateral_asymmetry_on_unilateral_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(
            _spec(
                laterality="left",
                compensation_rules=[
                    {"code": "bilateral_asymmetry", "threshold_deg": 15}
                ],
            )
        )


def test_empty_target_joints_rejected():
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate(_spec(target_joints=[]))


def test_required_landmarks_shoulder_abduction():
    from app.utils.landmarks import LANDMARK_INDEX

    required = derive_required_landmarks(_DEFAULT_EXERCISE)
    expected = sorted(
        {
            "left_shoulder",
            "right_shoulder",
            "left_hip",
            "right_hip",
            "left_elbow",
            "right_elbow",
            "left_wrist",
            "right_wrist",
        },
        key=lambda n: LANDMARK_INDEX[n],
    )
    assert required == expected


def test_required_landmarks_knee_squat():
    required = derive_required_landmarks(KNEE_SPEC)
    assert "left_knee" in required and "right_knee" in required
    assert "left_ankle" in required and "right_ankle" in required
    # anchors always present
    for anchor in ("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
        assert anchor in required


def test_required_landmarks_unilateral_right_mirrored():
    spec = _spec(
        laterality="right",
        secondary_angles=[],
        compensation_rules=[],
        primary_angle={
            "name": "elbow_flexion",
            "landmarks": ["left_shoulder", "left_elbow", "left_wrist"],
            "requires_3d": False,
        },
    )
    required = derive_required_landmarks(spec)
    # Right side is active ⇒ mirrored triplet landmarks present.
    assert "right_elbow" in required and "right_wrist" in required
    assert "left_elbow" not in required
