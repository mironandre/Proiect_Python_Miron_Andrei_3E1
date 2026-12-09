"""Exercise catalog API tests (E1-E5)."""

from __future__ import annotations

import copy

from tests.factories import _DEFAULT_EXERCISE


def _payload(**overrides):
    spec = copy.deepcopy(_DEFAULT_EXERCISE)
    spec.update(overrides)
    spec["code"] = overrides.get("code", "sh_abd_test")
    return spec


async def test_admin_can_create(client, make_user, auth_headers):
    admin, _ = await make_user("admin")
    headers = await auth_headers(admin)
    resp = await client.post("/api/v1/exercises", json=_payload(), headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["required_landmarks"]
    assert body["target_peak_deg"] == 150
    assert body["rest_angle_deg"] == 20
    assert body["target_rom_deg"] == 130
    assert body["created_by"] == str(admin.id)


async def test_verified_doctor_can_create(client, make_user, auth_headers):
    doctor, _ = await make_user("doctor", verified=True)
    headers = await auth_headers(doctor)
    resp = await client.post("/api/v1/exercises", json=_payload(), headers=headers)
    assert resp.status_code == 201, resp.text


async def test_patient_forbidden(client, make_user, auth_headers):
    patient, _ = await make_user("patient")
    headers = await auth_headers(patient)
    resp = await client.post("/api/v1/exercises", json=_payload(), headers=headers)
    assert resp.status_code == 403
    assert resp.json()["error_code"] == "FORBIDDEN"


async def test_unverified_doctor_forbidden(client, make_user, auth_headers):
    doctor, _ = await make_user("doctor", verified=False)
    headers = await auth_headers(doctor)
    resp = await client.post("/api/v1/exercises", json=_payload(), headers=headers)
    assert resp.status_code == 403
    assert resp.json()["error_code"] == "DOCTOR_NOT_VERIFIED"


async def test_duplicate_code_conflict(client, make_user, auth_headers):
    admin, _ = await make_user("admin")
    headers = await auth_headers(admin)
    await client.post("/api/v1/exercises", json=_payload(code="dup_code"), headers=headers)
    resp = await client.post(
        "/api/v1/exercises", json=_payload(code="dup_code"), headers=headers
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "EXERCISE_CODE_EXISTS"


async def test_doctor_edits_only_own(client, make_user, auth_headers, make_exercise):
    owner, _ = await make_user("doctor", verified=True)
    other, _ = await make_user("doctor", verified=True)
    exercise = await make_exercise(owner, code="owned_ex")
    headers = await auth_headers(other)
    resp = await client.patch(
        f"/api/v1/exercises/{exercise.id}", json={"name": "Hacked"}, headers=headers
    )
    assert resp.status_code == 404


async def test_admin_edits_any(client, make_user, auth_headers, make_exercise):
    owner, _ = await make_user("doctor", verified=True)
    admin, _ = await make_user("admin")
    exercise = await make_exercise(owner, code="owned_ex2")
    headers = await auth_headers(admin)
    resp = await client.patch(
        f"/api/v1/exercises/{exercise.id}", json={"name": "Renamed"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed"


async def test_soft_delete_hides_from_listing(
    client, make_user, auth_headers, make_exercise
):
    admin, _ = await make_user("admin")
    exercise = await make_exercise(admin, code="to_delete")
    headers = await auth_headers(admin)
    resp = await client.delete(f"/api/v1/exercises/{exercise.id}", headers=headers)
    assert resp.status_code == 204

    # Default listing (active only) must not include it.
    listing = await client.get("/api/v1/exercises", headers=headers)
    codes = [e["code"] for e in listing.json()["items"]]
    assert "to_delete" not in codes

    # Admin may request inactive.
    listing_all = await client.get(
        "/api/v1/exercises?is_active=false", headers=headers
    )
    codes_all = [e["code"] for e in listing_all.json()["items"]]
    assert "to_delete" in codes_all


async def test_filters_and_pagination(client, make_user, auth_headers, make_exercise):
    admin, _ = await make_user("admin")
    await make_exercise(
        admin,
        code="knee_x",
        body_region="knee",
        primary_angle={
            "name": "k",
            "landmarks": ["left_hip", "left_knee", "left_ankle"],
            "requires_3d": False,
        },
        peak_direction="decrease",
        min_angle=90,
        max_angle=170,
        tolerance=10,
        secondary_angles=[],
        compensation_rules=[],
    )
    await make_exercise(admin, code="shoulder_x", body_region="shoulder")
    headers = await auth_headers(admin)
    resp = await client.get("/api/v1/exercises?body_region=knee", headers=headers)
    codes = [e["code"] for e in resp.json()["items"]]
    assert "knee_x" in codes and "shoulder_x" not in codes


async def test_patient_reads_inactive_only_if_in_plan(
    client, make_user, auth_headers, make_exercise, make_plan
):
    admin, _ = await make_user("admin")
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    in_plan = await make_exercise(admin, code="inactive_in_plan", is_active=False)
    not_in_plan = await make_exercise(admin, code="inactive_not_in_plan", is_active=False)
    await make_plan(patient, doctor, [in_plan])

    headers = await auth_headers(patient)
    ok = await client.get(f"/api/v1/exercises/{in_plan.id}", headers=headers)
    assert ok.status_code == 200
    denied = await client.get(f"/api/v1/exercises/{not_in_plan.id}", headers=headers)
    assert denied.status_code == 404
