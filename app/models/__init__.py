"""Import all models so Alembic autogenerate sees the full metadata."""

from app.db.base import Base
from app.models.exercise import Exercise
from app.models.plan import PlanExercise, RehabilitationPlan
from app.models.user import DoctorPatientAssignment, RefreshToken, User

__all__ = [
    "Base",
    "DoctorPatientAssignment",
    "Exercise",
    "PlanExercise",
    "RefreshToken",
    "RehabilitationPlan",
    "User",
]
