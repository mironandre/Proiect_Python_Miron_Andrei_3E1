"""Import all models so Alembic autogenerate sees the full metadata."""

from app.db.base import Base
from app.models.user import DoctorPatientAssignment, RefreshToken, User

__all__ = [
    "Base",
    "DoctorPatientAssignment",
    "RefreshToken",
    "User",
]
