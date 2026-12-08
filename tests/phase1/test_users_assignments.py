"""User administration and doctor-patient assignment tests (U1-U11)."""

from __future__ import annotations

from app.models.enums import UserRole


async def test_admin_list_filter_pagination(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    await make_user(UserRole.PATIENT)
    await make_user(UserRole.DOCTOR, verified=False)
    headers = await auth_headers(admin)

    resp = await client.get("/api/v1/users?role=patient", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert all(u["role"] == "patient" for u in body["items"])
    assert body["limit"] == 20

    paged = await client.get("/api/v1/users?limit=1&offset=0", headers=headers)
    assert paged.status_code == 200
    assert len(paged.json()["items"]) == 1


async def test_admin_create_user(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    headers = await auth_headers(admin)
    resp = await client.post(
        "/api/v1/users",
        json={
            "email": "new@example.com",
            "password": "Password123",
            "full_name": "New User",
            "role": "patient",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["email"] == "new@example.com"


async def test_verify_only_doctor(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=False)
    headers = await auth_headers(admin)

    bad = await client.post(f"/api/v1/users/{patient.id}/verify", headers=headers)
    assert bad.status_code == 409
    assert bad.json()["error_code"] == "NOT_A_DOCTOR"

    ok = await client.post(f"/api/v1/users/{doctor.id}/verify", headers=headers)
    assert ok.status_code == 200
    assert ok.json()["is_verified"] is True


async def test_assign_unverified_doctor_conflict(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=False)
    headers = await auth_headers(admin)

    resp = await client.post(
        "/api/v1/assignments",
        json={"doctor_id": str(doctor.id), "patient_id": str(patient.id)},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "DOCTOR_NOT_VERIFIED"


async def test_duplicate_and_reactivate_assignment(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    headers = await auth_headers(admin)

    body = {"doctor_id": str(doctor.id), "patient_id": str(patient.id)}
    first = await client.post("/api/v1/assignments", json=body, headers=headers)
    assert first.status_code == 201
    assignment_id = first.json()["id"]

    dup = await client.post("/api/v1/assignments", json=body, headers=headers)
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "ASSIGNMENT_EXISTS"

    ended = await client.delete(
        f"/api/v1/assignments/{assignment_id}", headers=headers
    )
    assert ended.status_code == 204

    reactivated = await client.post("/api/v1/assignments", json=body, headers=headers)
    assert reactivated.status_code == 201
    assert reactivated.json()["is_active"] is True


async def test_doctors_me_patients_and_patients_me_doctors(
    client, make_user, auth_headers, assign
):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    await assign(doctor, patient)

    doc_headers = await auth_headers(doctor)
    patients = await client.get("/api/v1/doctors/me/patients", headers=doc_headers)
    assert patients.status_code == 200
    assert any(
        p["patient"]["id"] == str(patient.id) for p in patients.json()["items"]
    )

    pat_headers = await auth_headers(patient)
    doctors = await client.get("/api/v1/patients/me/doctors", headers=pat_headers)
    assert doctors.status_code == 200
    assert any(d["id"] == str(doctor.id) for d in doctors.json())


async def test_patient_cannot_read_other_patient(client, make_user, auth_headers):
    p1, _ = await make_user(UserRole.PATIENT)
    p2, _ = await make_user(UserRole.PATIENT)
    headers = await auth_headers(p1)
    resp = await client.get(f"/api/v1/users/{p2.id}", headers=headers)
    assert resp.status_code == 404


async def test_doctor_cannot_read_unassigned_patient(
    client, make_user, auth_headers
):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    headers = await auth_headers(doctor)
    resp = await client.get(f"/api/v1/users/{patient.id}", headers=headers)
    assert resp.status_code == 404


async def test_doctor_reads_assigned_patient(
    client, make_user, auth_headers, assign
):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    await assign(doctor, patient)
    headers = await auth_headers(doctor)
    resp = await client.get(f"/api/v1/users/{patient.id}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["id"] == str(patient.id)


async def test_ending_assignment_removes_access(
    client, make_user, auth_headers, assign
):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    row = await assign(doctor, patient)
    admin, _ = await make_user(UserRole.ADMIN)
    admin_headers = await auth_headers(admin)
    doc_headers = await auth_headers(doctor)

    before = await client.get(f"/api/v1/users/{patient.id}", headers=doc_headers)
    assert before.status_code == 200

    await client.delete(f"/api/v1/assignments/{row.id}", headers=admin_headers)

    after = await client.get(f"/api/v1/users/{patient.id}", headers=doc_headers)
    assert after.status_code == 404


async def test_admin_cannot_deactivate_self(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    headers = await auth_headers(admin)
    resp = await client.patch(
        f"/api/v1/users/{admin.id}/status",
        json={"is_active": False},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "CANNOT_DEACTIVATE_SELF"


async def test_deactivation_invalidates_tokens(client, make_user, auth_headers):
    admin, _ = await make_user(UserRole.ADMIN)
    patient, password = await make_user(UserRole.PATIENT)
    admin_headers = await auth_headers(admin)

    login = await client.post(
        "/api/v1/auth/login", json={"email": patient.email, "password": password}
    )
    pat_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    refresh = login.json()["refresh_token"]

    me = await client.get("/api/v1/auth/me", headers=pat_headers)
    assert me.status_code == 200

    await client.patch(
        f"/api/v1/users/{patient.id}/status",
        json={"is_active": False},
        headers=admin_headers,
    )

    disabled = await client.get("/api/v1/auth/me", headers=pat_headers)
    assert disabled.status_code == 403
    assert disabled.json()["error_code"] == "ACCOUNT_DISABLED"

    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh}
    )
    assert refreshed.status_code in (401, 403)
