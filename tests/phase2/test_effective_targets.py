"""Effective-target resolution (§2.5)."""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import ValidationAppError
from app.models.plan import PlanExercise
from app.services.plan_service import resolve_effective_targets


def _plan_exercise(exercise, **overrides) -> PlanExercise:
    return PlanExercise(
        plan_id=uuid.uuid4(),
        exercise_id=exercise.id,
        order_index=0,
        target_sets=overrides.get("target_sets"),
        target_reps=overrides.get("target_reps"),
        min_angle=overrides.get("min_angle"),
        max_angle=overrides.get("max_angle"),
        tolerance=overrides.get("tolerance"),
        target_rep_duration_ms=overrides.get("target_rep_duration_ms"),
        min_rep_duration_ms=overrides.get("min_rep_duration_ms"),
        max_rep_duration_ms=overrides.get("max_rep_duration_ms"),
        allow_overshoot=overrides.get("allow_overshoot"),
        compensation_overrides=overrides.get("compensation_overrides"),
    )


async def test_inherit_without_overrides(db, make_user, make_exercise):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(admin)
    pe = _plan_exercise(exercise)
    eff = resolve_effective_targets(pe, exercise)
    assert eff.target_sets == exercise.target_sets
    assert eff.target_reps == exercise.target_reps
    assert eff.expected_reps == exercise.target_sets * exercise.target_reps
    # increase ⇒ peak is max_angle, rest is min_angle
    assert eff.target_peak_deg == exercise.max_angle
    assert eff.rest_angle_deg == exercise.min_angle
    assert eff.target_rom_deg == exercise.max_angle - exercise.min_angle


async def test_override_scalars(db, make_user, make_exercise):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(admin)
    pe = _plan_exercise(exercise, target_sets=5, target_reps=8, tolerance=5)
    eff = resolve_effective_targets(pe, exercise)
    assert eff.target_sets == 5
    assert eff.target_reps == 8
    assert eff.expected_reps == 40
    assert eff.tolerance == 5


async def test_decrease_peak_direction(db, make_user, make_exercise):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(
        admin,
        peak_direction="decrease",
        min_angle=90,
        max_angle=170,
        tolerance=10,
        laterality="bilateral",
        compensation_rules=[],
        secondary_angles=[],
    )
    pe = _plan_exercise(exercise)
    eff = resolve_effective_targets(pe, exercise)
    assert eff.target_peak_deg == 90
    assert eff.rest_angle_deg == 170


async def test_compensation_override_replace_and_add(db, make_user, make_exercise):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(admin)
    pe = _plan_exercise(
        exercise,
        compensation_overrides=[
            # replace existing shoulder_hike threshold
            {"code": "shoulder_hike", "threshold_deg": 20, "min_duration_ms": 300},
            # add a new code
            {"code": "trunk_forward_lean", "threshold_deg": 40, "min_duration_ms": 400},
        ],
    )
    eff = resolve_effective_targets(pe, exercise)
    by_code = {r.code: r for r in eff.compensation_rules}
    assert by_code["shoulder_hike"].threshold_deg == 20
    assert "trunk_forward_lean" in by_code
    # original codes preserved
    assert "trunk_lateral_lean" in by_code


async def test_invalid_merge_rejected(db, make_user, make_exercise):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(admin)  # min 20 max 150
    # tolerance larger than half the ROM should fail re-validation.
    pe = _plan_exercise(exercise, tolerance=100)
    with pytest.raises(ValidationAppError):
        resolve_effective_targets(pe, exercise)
