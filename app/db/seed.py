"""Idempotent database seeding functions."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models.enums import PlanStatus, UserRole
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.user import DoctorPatientAssignment, User
from app.utils.landmarks import derive_required_landmarks

logger = get_logger("seed")


# §6.11 reference exercise catalog.
SEED_EXERCISES: list[dict] = [
    {
        "code": "shoulder_abduction",
        "name": "Shoulder Abduction",
        "description": (
            "Raise both arms sideways away from the body to the target height, "
            "then lower slowly under control."
        ),
        "body_region": "shoulder",
        "target_joints": ["shoulder"],
        "laterality": "bilateral",
        "recommended_camera_view": "frontal",
        "primary_angle": {
            "name": "shoulder_abduction",
            "landmarks": ["left_hip", "left_shoulder", "left_elbow"],
            "requires_3d": False,
        },
        "secondary_angles": [
            {
                "name": "elbow_extension",
                "landmarks": ["left_shoulder", "left_elbow", "left_wrist"],
                "requires_3d": False,
            }
        ],
        "peak_direction": "increase",
        "min_angle": 20,
        "max_angle": 150,
        "tolerance": 10,
        "target_sets": 3,
        "target_reps": 10,
        "target_rep_duration_ms": 3500,
        "min_rep_duration_ms": 2500,
        "max_rep_duration_ms": 4500,
        "allow_overshoot": True,
        "min_visibility": None,
        "compensation_rules": [
            {"code": "trunk_lateral_lean", "threshold_deg": 12, "min_duration_ms": 300},
            {"code": "shoulder_hike", "threshold_deg": 8, "min_duration_ms": 300},
            {"code": "bilateral_asymmetry", "threshold_deg": 15, "min_duration_ms": 300},
        ],
    },
    {
        "code": "knee_flexion_squat",
        "name": "Bodyweight Squat (Knee Flexion)",
        "description": (
            "Bend the knees to the target depth keeping knees aligned over the "
            "feet and the trunk upright, then rise."
        ),
        "body_region": "knee",
        "target_joints": ["knee", "hip"],
        "laterality": "bilateral",
        "recommended_camera_view": "frontal",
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
        "target_sets": 3,
        "target_reps": 10,
        "target_rep_duration_ms": 3000,
        "min_rep_duration_ms": 2000,
        "max_rep_duration_ms": 4500,
        "allow_overshoot": True,
        "min_visibility": None,
        "compensation_rules": [
            {"code": "knee_valgus", "threshold_deg": 10, "min_duration_ms": 300},
            {"code": "hip_drop", "threshold_deg": 6, "min_duration_ms": 300},
            {"code": "trunk_lateral_lean", "threshold_deg": 10, "min_duration_ms": 300},
            {"code": "trunk_forward_lean", "threshold_deg": 35, "min_duration_ms": 400},
            {"code": "bilateral_asymmetry", "threshold_deg": 12, "min_duration_ms": 300},
        ],
    },
    {
        "code": "elbow_flexion",
        "name": "Elbow Flexion",
        "description": (
            "Bend the elbow to raise the forearm towards the shoulder, then "
            "lower it slowly under control."
        ),
        "body_region": "elbow",
        "target_joints": ["elbow"],
        "laterality": "right",
        "recommended_camera_view": "frontal",
        "primary_angle": {
            "name": "elbow_flexion",
            "landmarks": ["left_shoulder", "left_elbow", "left_wrist"],
            "requires_3d": False,
        },
        "secondary_angles": [],
        "peak_direction": "decrease",
        "min_angle": 40,
        "max_angle": 165,
        "tolerance": 10,
        "target_sets": 3,
        "target_reps": 12,
        "target_rep_duration_ms": 3000,
        "min_rep_duration_ms": 2000,
        "max_rep_duration_ms": 4500,
        "allow_overshoot": True,
        "min_visibility": None,
        "compensation_rules": [
            {"code": "trunk_lateral_lean", "threshold_deg": 10, "min_duration_ms": 300},
            {"code": "shoulder_hike", "threshold_deg": 8, "min_duration_ms": 300},
        ],
    },
    {
        "code": "hip_abduction_standing",
        "name": "Standing Hip Abduction",
        "description": (
            "Lift the leg sideways away from the midline keeping the trunk "
            "upright, then return it under control."
        ),
        "body_region": "hip",
        "target_joints": ["hip"],
        "laterality": "left",
        "recommended_camera_view": "frontal",
        "primary_angle": {
            "name": "hip_abduction",
            "landmarks": ["left_shoulder", "left_hip", "left_knee"],
            "requires_3d": False,
        },
        "secondary_angles": [],
        "peak_direction": "decrease",
        "min_angle": 145,
        "max_angle": 178,
        "tolerance": 5,
        "target_sets": 3,
        "target_reps": 10,
        "target_rep_duration_ms": 3000,
        "min_rep_duration_ms": 2000,
        "max_rep_duration_ms": 4500,
        "allow_overshoot": True,
        "min_visibility": None,
        "compensation_rules": [
            {"code": "trunk_lateral_lean", "threshold_deg": 8, "min_duration_ms": 300},
            {"code": "hip_drop", "threshold_deg": 5, "min_duration_ms": 300},
        ],
    },
]


async def seed_admin(db: AsyncSession) -> User:
    """Create the first admin from ``FIRST_ADMIN_*`` if it does not exist."""
    settings = get_settings()
    email = settings.FIRST_ADMIN_EMAIL.strip().lower()
    result = await db.execute(select(User).where(User.email == email))
    admin = result.scalar_one_or_none()
    if admin is not None:
        return admin

    admin = User(
        email=email,
        full_name="Administrator",
        hashed_password=hash_password(settings.FIRST_ADMIN_PASSWORD),
        role=UserRole.ADMIN,
        is_active=True,
        is_verified=True,
    )
    db.add(admin)
    await db.commit()
    await db.refresh(admin)
    logger.info("seed.admin.created", email=email)
    return admin


async def seed_exercises(db: AsyncSession, created_by: User | None = None) -> list[Exercise]:
    """Upsert the four reference exercises of §6.11 (idempotent by ``code``)."""
    if created_by is None:
        created_by = await seed_admin(db)

    results: list[Exercise] = []
    for spec in SEED_EXERCISES:
        existing = await db.execute(
            select(Exercise).where(Exercise.code == spec["code"])
        )
        exercise = existing.scalar_one_or_none()
        required = derive_required_landmarks(spec)
        if exercise is None:
            exercise = Exercise(
                code=spec["code"],
                name=spec["name"],
                description=spec["description"],
                body_region=spec["body_region"],
                target_joints=spec["target_joints"],
                laterality=spec["laterality"],
                recommended_camera_view=spec["recommended_camera_view"],
                primary_angle=spec["primary_angle"],
                secondary_angles=spec["secondary_angles"],
                peak_direction=spec["peak_direction"],
                min_angle=spec["min_angle"],
                max_angle=spec["max_angle"],
                tolerance=spec["tolerance"],
                target_sets=spec["target_sets"],
                target_reps=spec["target_reps"],
                target_rep_duration_ms=spec["target_rep_duration_ms"],
                min_rep_duration_ms=spec["min_rep_duration_ms"],
                max_rep_duration_ms=spec["max_rep_duration_ms"],
                allow_overshoot=spec["allow_overshoot"],
                min_visibility=spec["min_visibility"],
                compensation_rules=spec["compensation_rules"],
                required_landmarks=required,
                is_active=True,
                created_by=created_by.id,
            )
            db.add(exercise)
        results.append(exercise)
    await db.commit()
    for exercise in results:
        await db.refresh(exercise)
    logger.info("seed.exercises.ready", count=len(results))
    return results


async def seed_demo(db: AsyncSession) -> None:
    """Create a demo doctor, patient, assignment and one active plan (idempotent)."""
    admin = await seed_admin(db)
    exercises = await seed_exercises(db, admin)
    by_code = {e.code: e for e in exercises}

    doctor = await _get_or_create_user(
        db,
        email="doctor@example.com",
        full_name="Demo Doctor",
        role=UserRole.DOCTOR,
        is_verified=True,
        license_number="LIC-DEMO-1",
    )
    patient = await _get_or_create_user(
        db,
        email="patient@example.com",
        full_name="Demo Patient",
        role=UserRole.PATIENT,
        is_verified=True,
    )

    assignment = (
        await db.execute(
            select(DoctorPatientAssignment).where(
                DoctorPatientAssignment.doctor_id == doctor.id,
                DoctorPatientAssignment.patient_id == patient.id,
            )
        )
    ).scalar_one_or_none()
    if assignment is None:
        db.add(
            DoctorPatientAssignment(
                doctor_id=doctor.id,
                patient_id=patient.id,
                assigned_by=admin.id,
                is_active=True,
            )
        )
        await db.commit()

    existing_plan = (
        await db.execute(
            select(RehabilitationPlan).where(
                RehabilitationPlan.patient_id == patient.id,
                RehabilitationPlan.title == "Demo Rehabilitation Plan",
            )
        )
    ).scalar_one_or_none()
    if existing_plan is None:
        plan = RehabilitationPlan(
            patient_id=patient.id,
            doctor_id=doctor.id,
            title="Demo Rehabilitation Plan",
            clinical_notes="Seeded demo plan.",
            start_date=date.today(),
            end_date=None,
            schedule={"days_of_week": ["MON", "WED", "FRI"]},
            status=PlanStatus.ACTIVE,
            version=1,
        )
        db.add(plan)
        await db.flush()
        db.add(
            PlanExercise(
                plan_id=plan.id,
                exercise_id=by_code["shoulder_abduction"].id,
                order_index=0,
            )
        )
        db.add(
            PlanExercise(
                plan_id=plan.id,
                exercise_id=by_code["knee_flexion_squat"].id,
                order_index=1,
            )
        )
        await db.commit()
    logger.info("seed.demo.ready")


async def _get_or_create_user(
    db: AsyncSession,
    *,
    email: str,
    full_name: str,
    role: UserRole,
    is_verified: bool,
    license_number: str | None = None,
) -> User:
    email = email.strip().lower()
    existing = (
        await db.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(
        email=email,
        full_name=full_name,
        hashed_password=hash_password("Password123"),
        role=role,
        is_active=True,
        is_verified=is_verified,
        license_number=license_number,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user
