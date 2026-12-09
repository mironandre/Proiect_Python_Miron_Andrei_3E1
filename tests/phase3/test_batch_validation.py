"""Motion batch validation table (§5.4.2)."""

from __future__ import annotations

import copy

import pytest


async def _start(client, headers, env):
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
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["session"]["id"]


def _frame(index, ts, **over):
    lm = {
        "left_shoulder": {"x": 0.57, "y": 0.30, "z": 0.0, "visibility": 0.99},
        "right_shoulder": {"x": 0.43, "y": 0.30, "z": 0.0, "visibility": 0.99},
        "left_hip": {"x": 0.57, "y": 0.62, "z": 0.0, "visibility": 0.99},
        "right_hip": {"x": 0.43, "y": 0.62, "z": 0.0, "visibility": 0.99},
        "left_elbow": {"x": 0.60, "y": 0.45, "z": 0.0, "visibility": 0.99},
        "right_elbow": {"x": 0.40, "y": 0.45, "z": 0.0, "visibility": 0.99},
        "left_wrist": {"x": 0.63, "y": 0.55, "z": 0.0, "visibility": 0.99},
        "right_wrist": {"x": 0.37, "y": 0.55, "z": 0.0, "visibility": 0.99},
    }
    lm.update(over.pop("landmarks", {}))
    return {"frame_index": index, "timestamp_ms": ts, "landmarks": lm, **over}


async def _env(session_env, auth_headers, client):
    env = await session_env()
    headers = await auth_headers(env["patient"])
    session_id = await _start(client, headers, env)
    return session_id, headers


async def test_missing_required_joint(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    frame = _frame(0, 100.0)
    del frame["landmarks"]["left_elbow"]
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [frame]},
        headers=headers,
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == "MOTION_VALIDATION_FAILED"
    assert body["details"][0]["frame_index"] == 0
    assert "left_elbow" in body["details"][0]["missing_landmarks"]


async def test_visibility_out_of_range(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    frame = _frame(0, 100.0)
    frame["landmarks"]["left_elbow"]["visibility"] = 1.5
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [frame]},
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "VALIDATION_ERROR"


async def test_low_confidence_accepted(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    frame = _frame(0, 100.0)
    frame["landmarks"]["left_elbow"]["visibility"] = 0.1
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [frame]},
        headers=headers,
    )
    assert resp.status_code == 202
    assert resp.json()["low_confidence_frames"] == 1
    assert resp.json()["accepted_frames"] == 1


async def test_duplicate_and_out_of_order_dropped(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    # First batch: 8 increasing + 1 duplicate timestamp ⇒ 1/9 dropped (<= 0.2).
    frames = [_frame(i, 100.0 + i * 50.0) for i in range(8)]
    frames.append(_frame(8, 100.0 + 7 * 50.0))  # duplicate of the last timestamp
    first = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": frames},
        headers=headers,
    )
    assert first.status_code == 202, first.text
    assert first.json()["accepted_frames"] == 8
    assert first.json()["dropped_frames"][0]["reason"] == "duplicate_timestamp"

    # Second batch: 1 earlier frame (out_of_order) + 5 later ⇒ 1/6 dropped (<= 0.2).
    second_frames = [_frame(0, 200.0)] + [
        _frame(i, 600.0 + i * 50.0) for i in range(1, 6)
    ]
    second = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 1, "frames": second_frames},
        headers=headers,
    )
    assert second.status_code == 202, second.text
    assert second.json()["accepted_frames"] == 5
    assert second.json()["dropped_frames"][0]["reason"] == "out_of_order"


async def test_drop_ratio_rejected(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    # Many duplicates ⇒ drop ratio > 0.2 ⇒ whole batch rejected.
    frames = [_frame(0, 100.0)] + [_frame(i, 100.0) for i in range(1, 10)]
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": frames},
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "MOTION_VALIDATION_FAILED"


async def test_batch_sequence_error(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 1, "frames": [_frame(0, 100.0)]},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "BATCH_SEQUENCE_ERROR"
    assert resp.json()["details"]["expected_batch_seq"] == 0


async def test_idempotent_replay(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    batch = {"batch_seq": 0, "frames": [_frame(0, 100.0), _frame(1, 200.0)]}
    first = await client.post(
        f"/api/v1/sessions/{session_id}/batches", json=batch, headers=headers
    )
    assert first.status_code == 202
    replay = await client.post(
        f"/api/v1/sessions/{session_id}/batches", json=batch, headers=headers
    )
    assert replay.status_code == 202
    assert replay.json()["duplicate_batch"] is True
    # Counters unchanged.
    assert replay.json()["total_frames"] == first.json()["total_frames"]


async def test_batch_conflict(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    batch = {"batch_seq": 0, "frames": [_frame(0, 100.0), _frame(1, 200.0)]}
    await client.post(
        f"/api/v1/sessions/{session_id}/batches", json=batch, headers=headers
    )
    different = copy.deepcopy(batch)
    different["frames"][0]["timestamp_ms"] = 101.0
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches", json=different, headers=headers
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "BATCH_CONFLICT"


async def test_gap_warning(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    frames = [_frame(0, 100.0), _frame(1, 600.0)]  # 500ms gap > MAX_GAP_MS(300)
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": frames},
        headers=headers,
    )
    assert resp.status_code == 202
    assert resp.json()["gap_warnings"]


async def test_batches_into_aborted_session(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    await client.post(f"/api/v1/sessions/{session_id}/abort", headers=headers)
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [_frame(0, 100.0)]},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "INVALID_SESSION_STATE"


async def test_list_landmark_form_accepted(client, session_env, auth_headers):
    from app.utils.landmarks import LANDMARK_INDEX

    session_id, headers = await _env(session_env, auth_headers, client)
    # Build a 33-item list; put valid coords at the required indices.
    landmarks = [{"x": 0.5, "y": 0.5, "z": 0.0, "visibility": 0.99} for _ in range(33)]
    coords = {
        "left_shoulder": (0.57, 0.30),
        "right_shoulder": (0.43, 0.30),
        "left_hip": (0.57, 0.62),
        "right_hip": (0.43, 0.62),
        "left_elbow": (0.60, 0.45),
        "right_elbow": (0.40, 0.45),
    }
    for name, (x, y) in coords.items():
        landmarks[LANDMARK_INDEX[name]] = {"x": x, "y": y, "z": 0.0, "visibility": 0.99}
    frame = {"frame_index": 0, "timestamp_ms": 100.0, "landmarks": landmarks}
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [frame]},
        headers=headers,
    )
    assert resp.status_code == 202, resp.text


async def test_wrong_landmark_list_length(client, session_env, auth_headers):
    session_id, headers = await _env(session_env, auth_headers, client)
    frame = {"frame_index": 0, "timestamp_ms": 100.0, "landmarks": [{"x": 0, "y": 0}]}
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        json={"batch_seq": 0, "frames": [frame]},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
async def test_non_finite_rejected(client, session_env, auth_headers, bad):
    session_id, headers = await _env(session_env, auth_headers, client)
    # JSON cannot carry NaN/Inf directly; send as a raw string body.
    import json

    frame = _frame(0, 100.0)
    frame["landmarks"]["left_elbow"]["x"] = bad
    raw = json.dumps({"batch_seq": 0, "frames": [frame]})
    resp = await client.post(
        f"/api/v1/sessions/{session_id}/batches",
        content=raw,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert resp.status_code == 422
