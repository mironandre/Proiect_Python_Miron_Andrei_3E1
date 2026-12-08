"""Error envelope shape and request-id handling."""

from __future__ import annotations

import uuid

_ENVELOPE_KEYS = {"error_code", "message", "details", "timestamp", "request_id"}


async def test_unknown_route_envelope(client):
    resp = await client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert _ENVELOPE_KEYS <= set(body)
    assert "detail" not in body
    assert body["error_code"] == "NOT_FOUND"
    assert body["request_id"] == resp.headers["X-Request-ID"]


async def test_wrong_method_envelope(client):
    resp = await client.delete("/api/v1/auth/login")
    assert resp.status_code == 405
    body = resp.json()
    assert body["error_code"] == "METHOD_NOT_ALLOWED"
    assert "detail" not in body


async def test_validation_error_envelope(client):
    resp = await client.post("/api/v1/auth/register", json={"email": "not-an-email"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == "VALIDATION_ERROR"
    assert isinstance(body["details"], list)
    assert body["request_id"] == resp.headers["X-Request-ID"]


async def test_inbound_request_id_echoed(client):
    rid = str(uuid.uuid4())
    resp = await client.get("/health", headers={"X-Request-ID": rid})
    assert resp.headers["X-Request-ID"] == rid


async def test_invalid_request_id_replaced(client):
    resp = await client.get("/health", headers={"X-Request-ID": "not-a-uuid"})
    echoed = resp.headers["X-Request-ID"]
    assert echoed != "not-a-uuid"
    uuid.UUID(echoed)  # must be a valid UUID
