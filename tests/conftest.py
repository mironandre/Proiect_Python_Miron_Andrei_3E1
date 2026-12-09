"""Shared pytest fixtures: settings, engine, client and auth helpers."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

# Configure the environment before any application module reads settings.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-characters-long-xyz")
os.environ.setdefault("BCRYPT_ROUNDS", "4")

import httpx  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.models.user import DoctorPatientAssignment, User  # noqa: E402

# Ensure settings are cached with the test environment.
get_settings.cache_clear()


@pytest.fixture(autouse=True)
def settings(tmp_path):
    """Provide test settings with a temporary trace directory."""
    s = get_settings()
    s.TRACE_STORAGE_DIR = str(tmp_path / "traces")
    os.makedirs(s.TRACE_STORAGE_DIR, exist_ok=True)
    return s


@pytest_asyncio.fixture
async def engine():
    """In-memory SQLite engine with the schema created per test."""
    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    from sqlalchemy import event

    @event.listens_for(eng.sync_engine, "connect")
    def _fk_on(dbapi_connection, _record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


@pytest_asyncio.fixture
async def db(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(session_factory) -> AsyncIterator[httpx.AsyncClient]:
    """HTTP client bound to the test session factory via dependency override."""

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _override_get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as http_client:
        yield http_client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
def make_user(session_factory):
    """Factory inserting a user directly; returns ``(user, password)``."""
    from app.core.security import hash_password

    async def _make(
        role: UserRole | str = UserRole.PATIENT,
        *,
        verified: bool = True,
        active: bool = True,
        email: str | None = None,
        password: str = "Password123",
    ) -> tuple[User, str]:
        role_enum = UserRole(role) if isinstance(role, str) else role
        if email is None:
            email = f"{role_enum.value}-{os.urandom(4).hex()}@example.com"
        user = User(
            email=email.strip().lower(),
            full_name=f"Test {role_enum.value}",
            hashed_password=hash_password(password),
            role=role_enum,
            is_active=active,
            is_verified=verified if role_enum == UserRole.DOCTOR else True,
            license_number="LIC-123" if role_enum == UserRole.DOCTOR else None,
        )
        async with session_factory() as session:
            session.add(user)
            await session.commit()
            await session.refresh(user)
        return user, password

    return _make


@pytest_asyncio.fixture
def auth_headers(client):
    """Log in through the API and return a Bearer header for a user."""

    async def _headers(user_or_email, password: str = "Password123") -> dict[str, str]:
        email = user_or_email.email if isinstance(user_or_email, User) else user_or_email
        resp = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        assert resp.status_code == 200, resp.text
        token = resp.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest_asyncio.fixture
def assign(session_factory):
    """Insert an active doctor-patient assignment."""

    async def _assign(doctor: User, patient: User) -> DoctorPatientAssignment:
        row = DoctorPatientAssignment(
            doctor_id=doctor.id,
            patient_id=patient.id,
            assigned_by=doctor.id,
            is_active=True,
        )
        async with session_factory() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
        return row

    return _assign


@pytest_asyncio.fixture
def make_exercise(session_factory):
    """Insert an exercise directly; returns the ORM row."""
    from tests import factories

    async def _make(created_by: User, **overrides):
        async with session_factory() as session:
            return await factories.create_exercise(session, created_by, **overrides)

    return _make


@pytest_asyncio.fixture
def make_plan(session_factory):
    """Insert a plan with exercises directly; returns the ORM row."""
    from tests import factories

    async def _make(patient: User, doctor: User, exercises, **overrides):
        async with session_factory() as session:
            return await factories.create_plan(
                session, patient, doctor, exercises, **overrides
            )

    return _make


@pytest_asyncio.fixture
def session_env(make_user, assign, make_exercise, make_plan):
    """Set up a patient with an active plan containing one exercise.

    Returns a dict with ``patient``, ``doctor``, ``exercise``, ``plan`` and the
    ``plan_exercise_id``.
    """

    async def _env(**exercise_overrides):
        doctor, _ = await make_user("doctor", verified=True)
        patient, _ = await make_user("patient")
        await assign(doctor, patient)
        exercise = await make_exercise(doctor, **exercise_overrides)
        plan = await make_plan(patient, doctor, [exercise])
        return {
            "patient": patient,
            "doctor": doctor,
            "exercise": exercise,
            "plan": plan,
        }

    return _env
