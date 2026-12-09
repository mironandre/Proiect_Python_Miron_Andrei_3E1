"""Plan authorization and scoping (§5.3)."""

from __future__ import annotations

from datetime import date


def _plan_payload(patient, exercise, **extra):
    body = {
        "patient_id": str(patient.id),
        "title": "Plan",
        "start_date": str(date.today()),
        "schedule": {"days_of_week": ["MON"]},
        "exercises": [{"exercise_id": str(exercise.id)}],
    }
    body.update(extra)
    return body


async def test_unassigned_doctor_cannot_create(
    client, make_user, make_exercise, auth_headers
):
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    exercise = await make_exercise(doctor)
    headers = await auth_headers(doctor)
    resp = await client.post(
        "/api/v1/plans", json=_plan_payload(patient, exercise), headers=headers
    )
    assert resp.status_code == 404


async def test_patient_cannot_read_other_plan(
    client, make_user, assign, make_exercise, make_plan, auth_headers
):
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    other_patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor)
    plan = await make_plan(patient, doctor, [exercise])
    headers = await auth_headers(other_patient)
    resp = await client.get(f"/api/v1/plans/{plan.id}", headers=headers)
    assert resp.status_code == 404


async def test_ended_assignment_removes_access(
    client, make_user, assign, make_exercise, make_plan, auth_headers
):
    admin, _ = await make_user("admin")
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    assignment = await assign(doctor, patient)
    exercise = await make_exercise(doctor)
    plan = await make_plan(patient, doctor, [exercise])

    dheaders = await auth_headers(doctor)
    ok = await client.get(f"/api/v1/plans/{plan.id}", headers=dheaders)
    assert ok.status_code == 200

    # Admin ends the assignment.
    aheaders = await auth_headers(admin)
    end = await client.delete(f"/api/v1/assignments/{assignment.id}", headers=aheaders)
    assert end.status_code == 204

    denied = await client.get(f"/api/v1/plans/{plan.id}", headers=dheaders)
    assert denied.status_code == 404


async def test_admin_without_doctor_id_422(
    client, make_user, assign, make_exercise, auth_headers
):
    admin, _ = await make_user("admin")
    doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(admin)
    headers = await auth_headers(admin)
    resp = await client.post(
        "/api/v1/plans", json=_plan_payload(patient, exercise), headers=headers
    )
    assert resp.status_code == 422


async def test_doctor_different_doctor_id_422(
    client, make_user, assign, make_exercise, auth_headers
):
    doctor, _ = await make_user("doctor", verified=True)
    other_doctor, _ = await make_user("doctor", verified=True)
    patient, _ = await make_user("patient")
    await assign(doctor, patient)
    exercise = await make_exercise(doctor)
    headers = await auth_headers(doctor)
    resp = await client.post(
        "/api/v1/plans",
        json=_plan_payload(patient, exercise, doctor_id=str(other_doctor.id)),
        headers=headers,
    )
    assert resp.status_code == 422
