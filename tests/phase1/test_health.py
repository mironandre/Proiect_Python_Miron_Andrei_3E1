"""Liveness and readiness endpoint tests."""

from __future__ import annotations

from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import app


async def test_health_liveness(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "version" in body


async def test_health_ready_ok(client):
    resp = await client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "database": "ok"}


async def test_health_ready_db_unavailable(client):
    async def _broken_db():
        class _Session:
            async def execute(self, *_args, **_kwargs):
                raise OperationalError("SELECT 1", {}, Exception("boom"))

        yield _Session()

    app.dependency_overrides[get_db] = _broken_db
    try:
        resp = await client.get("/health/ready")
    finally:
        # Restore handled by the client fixture teardown; re-set explicitly here
        # is unnecessary because each test gets a fresh override from the fixture.
        pass
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["database"] == "error"
