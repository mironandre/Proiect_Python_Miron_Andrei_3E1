"""Session authorization and scoping (S1-S6)."""

from __future__ import annotations


async def _start(client, headers, env):
    return await client.post(
        "/api/v1/sessions/start",
        json={
            "plan_id": str(env["plan"].id),
            "exercise_id": str(env["exercise"].id),
            "coordinate_space": "2D",
            "device_fps": 30,
            "landmark_source": "image_normalized",
            "video_width_px": 1280,
            "video_height_px": 720,
        },
        headers=headers,
    )


async def test_no_token_401(client, session_env):
    env = await session_env()
    resp = await client.post(
        "/api/v1/sessions/start",
        json={
            "plan_id": str(env["plan"].id),
            "exercise_id": str(env["exercise"].id),
            "coordinate_space": "2D",
            "device_fps": 30,
            "landmark_source": "image_normalized",
            "video_width_px": 1280,
            "video_height_px": 720,
        },
    )
    assert resp.status_code == 401


async def test_doctor_cannot_start(client, session_env, auth_headers):
    env = await session_env()
    headers = await auth_headers(env["doctor"])
    resp = await _start(client, headers, env)
    assert resp.status_code == 403


async def test_other_patient_cannot_read(client, session_env, auth_headers, make_user):
    env = await session_env()
    pheaders = await auth_headers(env["patient"])
    started = await _start(client, pheaders, env)
    session_id = started.json()["session"]["id"]

    other, _ = await make_user("patient")
    oheaders = await auth_headers(other)
    resp = await client.get(f"/api/v1/sessions/{session_id}", headers=oheaders)
    assert resp.status_code == 404


async def test_assigned_doctor_can_read(client, session_env, auth_headers):
    env = await session_env()
    pheaders = await auth_headers(env["patient"])
    started = await _start(client, pheaders, env)
    session_id = started.json()["session"]["id"]

    dheaders = await auth_headers(env["doctor"])
    resp = await client.get(f"/api/v1/sessions/{session_id}", headers=dheaders)
    assert resp.status_code == 200


async def test_admin_can_read(client, session_env, auth_headers, make_user):
    env = await session_env()
    pheaders = await auth_headers(env["patient"])
    started = await _start(client, pheaders, env)
    session_id = started.json()["session"]["id"]

    admin, _ = await make_user("admin")
    aheaders = await auth_headers(admin)
    resp = await client.get(f"/api/v1/sessions/{session_id}", headers=aheaders)
    assert resp.status_code == 200
