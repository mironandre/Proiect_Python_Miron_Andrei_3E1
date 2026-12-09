"""Session lifecycle: start, batches, finalize, abort, sweep (S1-S4, §5.4.1)."""

from __future__ import annotations

from datetime import UTC, date, timedelta

import pytest

from app.models.enums import SessionStatus
from app.utils.synthetic import generate_session_frames


async def _start(client, headers, plan, exercise):
    return await client.post(
        "/api/v1/sessions/start",
        json={
            "plan_id": str(plan.id),
            "exercise_id": str(exercise.id),
            "coordinate_space": "2D",
            "device_fps": 30,
            "landmark_source": "image_normalized",
            "video_width_px": 1280,
            "video_height_px": 720,
        },
        headers=headers,
    )


def _batches(n_reps=10, n_sets=1, seed=0):
    sess = generate_session_frames(
        "shoulder_abduction",
        n_reps=n_reps,
        n_sets=n_sets,
        noise_std=0.002,
        seed=seed,
    )
    # Split frames into three batches.
    frames = sess.frames
    third = len(frames) // 3
    chunks = [frames[:third], frames[third : 2 * third], frames[2 * third :]]
    return [
        {"batch_seq": i, "frames": chunk} for i, chunk in enumerate(chunks) if chunk
    ]


async def test_happy_path(client, session_env, auth_headers):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    started = await _start(client, headers, env["plan"], env["exercise"])
    assert started.status_code == 201, started.text
    body = started.json()
    assert body["next_batch_seq"] == 0
    assert body["required_landmarks"]
    session_id = body["session"]["id"]

    for batch in _batches():
        resp = await client.post(
            f"/api/v1/sessions/{session_id}/batches", json=batch, headers=headers
        )
        assert resp.status_code == 202, resp.text

    fin = await client.post(f"/api/v1/sessions/{session_id}/finalize", json={}, headers=headers)
    assert fin.status_code == 200, fin.text
    session = fin.json()["session"]
    assert session["status"] == "completed"
    assert session["quality"] is not None
    assert session["duration_ms"] is not None


async def test_second_start_conflicts(client, session_env, auth_headers):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    await _start(client, headers, env["plan"], env["exercise"])
    second = await _start(client, headers, env["plan"], env["exercise"])
    assert second.status_code == 409
    assert second.json()["error_code"] == "SESSION_ALREADY_IN_PROGRESS"


async def test_abort(client, session_env, auth_headers):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    started = await _start(client, headers, env["plan"], env["exercise"])
    session_id = started.json()["session"]["id"]
    resp = await client.post(f"/api/v1/sessions/{session_id}/abort", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "aborted"


async def test_abort_after_finalize_invalid(client, session_env, auth_headers):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    started = await _start(client, headers, env["plan"], env["exercise"])
    session_id = started.json()["session"]["id"]
    for batch in _batches():
        await client.post(
            f"/api/v1/sessions/{session_id}/batches", json=batch, headers=headers
        )
    await client.post(f"/api/v1/sessions/{session_id}/finalize", json={}, headers=headers)
    resp = await client.post(f"/api/v1/sessions/{session_id}/abort", headers=headers)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "INVALID_SESSION_STATE"


async def test_plan_not_active(
    client, make_user, assign, make_exercise, make_plan, auth_headers
):
    from app.models.enums import PlanStatus

    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor)
    plan = await make_plan(patient, doctor, [exercise], status=PlanStatus.PAUSED)
    headers = await auth_headers(patient)
    resp = await _start(client, headers, plan, exercise)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "PLAN_NOT_ACTIVE"


async def test_plan_out_of_date_range(
    client, make_user, assign, make_exercise, make_plan, auth_headers
):
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor)
    plan = await make_plan(
        patient,
        doctor,
        [exercise],
        start_date=date.today() - timedelta(days=10),
        end_date=date.today() - timedelta(days=1),
    )
    headers = await auth_headers(patient)
    resp = await _start(client, headers, plan, exercise)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "PLAN_NOT_ACTIVE"


async def test_exercise_not_in_plan_404(
    client, session_env, make_exercise, auth_headers
):
    env = await session_env()
    other = await make_exercise(env["doctor"], code="not_in_plan_ex")
    headers = await auth_headers(env["patient"])
    resp = await _start(client, headers, env["plan"], other)
    assert resp.status_code == 404


async def test_inactive_exercise(
    client, make_user, assign, make_exercise, make_plan, auth_headers
):
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor, is_active=False)
    plan = await make_plan(patient, doctor, [exercise])
    headers = await auth_headers(patient)
    resp = await _start(client, headers, plan, exercise)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "EXERCISE_INACTIVE"


async def test_stale_session_swept(
    client, session_env, auth_headers, session_factory, monkeypatch
):
    from app.models.session import ExerciseSession
    from app.services import session_service

    env = await session_env()
    headers = await auth_headers(env["patient"])
    started = await _start(client, headers, env["plan"], env["exercise"])
    session_id = started.json()["session"]["id"]

    # Age the session past the idle timeout.
    import uuid
    from datetime import datetime

    async with session_factory() as s:
        row = await s.get(ExerciseSession, uuid.UUID(session_id))
        row.started_at = datetime(2000, 1, 1, tzinfo=UTC)
        row.last_batch_at = None
        await s.commit()

    # Starting a new session triggers the lazy sweep ⇒ old one aborted.
    second = await _start(client, headers, env["plan"], env["exercise"])
    assert second.status_code == 201, second.text

    async with session_factory() as s:
        row = await s.get(ExerciseSession, uuid.UUID(session_id))
        assert row.status == SessionStatus.ABORTED

    assert session_service is not None


@pytest.mark.parametrize("missing", ["video_width_px", "video_height_px"])
async def test_image_normalized_requires_dims(
    client, session_env, auth_headers, missing
):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    body = {
        "plan_id": str(env["plan"].id),
        "exercise_id": str(env["exercise"].id),
        "coordinate_space": "2D",
        "device_fps": 30,
        "landmark_source": "image_normalized",
        "video_width_px": 1280,
        "video_height_px": 720,
    }
    body.pop(missing)
    resp = await client.post("/api/v1/sessions/start", json=body, headers=headers)
    assert resp.status_code == 422
