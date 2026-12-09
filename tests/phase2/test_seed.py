"""Seed idempotency and content (§6.11)."""

from __future__ import annotations

from sqlalchemy import func, select

from app.db.seed import seed_demo, seed_exercises
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan


async def test_seed_exercises_idempotent(db):
    await seed_exercises(db)
    await seed_exercises(db)
    count = (
        await db.execute(select(func.count()).select_from(Exercise))
    ).scalar_one()
    assert count == 4


async def test_seed_exercises_content(db):
    await seed_exercises(db)
    rows = {
        e.code: e
        for e in (await db.execute(select(Exercise))).scalars().all()
    }
    assert set(rows) == {
        "shoulder_abduction",
        "knee_flexion_squat",
        "elbow_flexion",
        "hip_abduction_standing",
    }
    sh = rows["shoulder_abduction"]
    assert sh.peak_direction.value == "increase"
    assert sh.min_angle == 20 and sh.max_angle == 150
    assert sh.required_landmarks  # derived

    elbow = rows["elbow_flexion"]
    assert elbow.laterality.value == "right"
    assert elbow.peak_direction.value == "decrease"


async def test_seed_demo_idempotent(db):
    await seed_demo(db)
    await seed_demo(db)
    plans = (
        await db.execute(select(func.count()).select_from(RehabilitationPlan))
    ).scalar_one()
    assert plans == 1
    pes = (
        await db.execute(select(func.count()).select_from(PlanExercise))
    ).scalar_one()
    assert pes == 2
