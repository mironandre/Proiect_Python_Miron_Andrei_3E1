"""Idempotent database seeding functions."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models.enums import UserRole
from app.models.user import User

logger = get_logger("seed")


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
