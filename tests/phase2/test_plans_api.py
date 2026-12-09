"""Rehabilitation plan API tests (P1-P11)."""

from __future__ import annotations

from datetime import date, timedelta


async def _setup(make_user, assign, make_exercise):
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor, code="plan_ex_1")
    exercise2 = await make_exercise(doctor, code="plan_ex_2")
    return doctor, patient, exercise, exercise2


async def test_create_plan_with_overrides(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, patient, exercise, _ = await _setup(make_user, assign, make_exercise)
    headers = await auth_headers(doctor)
    payload = {
        "patient_id": str(patient.id),
        "title": "Knee recovery",
        "start_date": str(date.today()),
        "schedule": {"days_of_week": ["MON", "WED"]},
        "exercises": [
            {"exercise_id": str(exercise.id), "target_sets": 5}
        ],
    }
    resp = await client.post("/api/v1/plans", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["version"] == 1
    pe = body["exercises"][0]
    assert pe["overrides"] == {"target_sets": 5}
    assert pe["effective"]["target_sets"] == 5


async def test_add_update_remove_reorder(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, patient, exercise, exercise2 = await _setup(
        make_user, assign, make_exercise
    )
    headers = await auth_headers(doctor)
    create = await client.post(
        "/api/v1/plans",
        json={
            "patient_id": str(patient.id),
            "title": "Plan",
            "start_date": str(date.today()),
            "schedule": {"days_of_week": ["MON"]},
            "exercises": [{"exercise_id": str(exercise.id)}],
        },
        headers=headers,
    )
    plan = create.json()
    plan_id = plan["id"]
    assert plan["version"] == 1

    # Add a second exercise ⇒ version bump.
    add = await client.post(
        f"/api/v1/plans/{plan_id}/exercises",
        json={"exercise_id": str(exercise2.id)},
        headers=headers,
    )
    assert add.status_code == 201
    pe2_id = add.json()["id"]

    got = await client.get(f"/api/v1/plans/{plan_id}", headers=headers)
    assert got.json()["version"] == 2

    # Adding the same exercise again ⇒ conflict.
    dup = await client.post(
        f"/api/v1/plans/{plan_id}/exercises",
        json={"exercise_id": str(exercise2.id)},
        headers=headers,
    )
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "EXERCISE_ALREADY_IN_PLAN"

    # Reorder (permutation).
    pe1_id = got.json()["exercises"][0]["id"]
    reorder = await client.put(
        f"/api/v1/plans/{plan_id}/exercises/order",
        json={"ordered_plan_exercise_ids": [pe2_id, pe1_id]},
        headers=headers,
    )
    assert reorder.status_code == 200
    order = [e["id"] for e in reorder.json()["exercises"]]
    assert order == [pe2_id, pe1_id]

    # Update override.
    upd = await client.patch(
        f"/api/v1/plans/{plan_id}/exercises/{pe2_id}",
        json={"target_reps": 7},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["effective"]["target_reps"] == 7

    # Remove one.
    rm = await client.delete(
        f"/api/v1/plans/{plan_id}/exercises/{pe2_id}", headers=headers
    )
    assert rm.status_code == 204


async def test_cannot_remove_last_exercise(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, patient, exercise, _ = await _setup(make_user, assign, make_exercise)
    headers = await auth_headers(doctor)
    create = await client.post(
        "/api/v1/plans",
        json={
            "patient_id": str(patient.id),
            "title": "Plan",
            "start_date": str(date.today()),
            "schedule": {"days_of_week": ["MON"]},
            "exercises": [{"exercise_id": str(exercise.id)}],
        },
        headers=headers,
    )
    plan = create.json()
    pe_id = plan["exercises"][0]["id"]
    resp = await client.delete(
        f"/api/v1/plans/{plan['id']}/exercises/{pe_id}", headers=headers
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "PLAN_REQUIRES_EXERCISE"


async def test_status_transitions(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, patient, exercise, _ = await _setup(make_user, assign, make_exercise)
    headers = await auth_headers(doctor)
    create = await client.post(
        "/api/v1/plans",
        json={
            "patient_id": str(patient.id),
            "title": "Plan",
            "start_date": str(date.today()),
            "schedule": {"days_of_week": ["MON"]},
            "exercises": [{"exercise_id": str(exercise.id)}],
        },
        headers=headers,
    )
    plan_id = create.json()["id"]

    pause = await client.patch(
        f"/api/v1/plans/{plan_id}", json={"status": "paused"}, headers=headers
    )
    assert pause.status_code == 200
    assert pause.json()["status"] == "paused"

    complete = await client.patch(
        f"/api/v1/plans/{plan_id}", json={"status": "completed"}, headers=headers
    )
    assert complete.status_code == 200

    # completed is terminal.
    reopen = await client.patch(
        f"/api/v1/plans/{plan_id}", json={"status": "active"}, headers=headers
    )
    assert reopen.status_code == 409
    assert reopen.json()["error_code"] == "INVALID_PLAN_TRANSITION"


async def test_patient_plan_endpoints(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, patient, exercise, _ = await _setup(make_user, assign, make_exercise)
    dheaders = await auth_headers(doctor)
    await client.post(
        "/api/v1/plans",
        json={
            "patient_id": str(patient.id),
            "title": "Active Plan",
            "start_date": str(date.today() - timedelta(days=1)),
            "schedule": {"days_of_week": ["MON"]},
            "exercises": [{"exercise_id": str(exercise.id)}],
        },
        headers=dheaders,
    )
    pheaders = await auth_headers(patient)
    plans = await client.get("/api/v1/patients/me/plans", headers=pheaders)
    assert plans.status_code == 200
    assert plans.json()["total"] == 1

    targets = await client.get("/api/v1/patients/me/targets", headers=pheaders)
    assert targets.status_code == 200
    assert len(targets.json()) == 1
    assert targets.json()[0]["effective"]["exercise_id"] == str(exercise.id)


async def test_targets_exclude_out_of_range(
    client, make_user, assign, make_exercise, auth_headers, make_plan
):
    doctor, patient, exercise, _ = await _setup(make_user, assign, make_exercise)
    # A plan whose range ended yesterday should not appear in targets.
    await make_plan(
        patient,
        doctor,
        [exercise],
        start_date=date.today() - timedelta(days=10),
        end_date=date.today() - timedelta(days=1),
    )
    pheaders = await auth_headers(patient)
    targets = await client.get("/api/v1/patients/me/targets", headers=pheaders)
    assert targets.json() == []
