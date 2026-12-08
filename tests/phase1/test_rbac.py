"""Parametrised RBAC matrix over Phase-1 endpoints."""

from __future__ import annotations

import pytest

from app.models.enums import UserRole

# Role-restricted endpoints: (method, path, allowed_roles).
ADMIN_ONLY = [
    ("GET", "/api/v1/users"),
    ("POST", "/api/v1/users"),
]
DOCTOR_ONLY = [
    ("GET", "/api/v1/doctors/me/patients"),
]
PATIENT_ONLY = [
    ("GET", "/api/v1/patients/me/doctors"),
]


@pytest.mark.parametrize("method,path", ADMIN_ONLY)
async def test_admin_only_endpoints(client, make_user, auth_headers, method, path):
    admin, _ = await make_user(UserRole.ADMIN)
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)

    # No token -> 401.
    anon = await client.request(method, path)
    assert anon.status_code == 401, (method, path)

    # Wrong role -> 403.
    for user in (patient, doctor):
        headers = await auth_headers(user)
        resp = await client.request(method, path, headers=headers, json={})
        assert resp.status_code == 403, (method, path, user.role)

    # Admin allowed (not 401/403).
    admin_headers = await auth_headers(admin)
    allowed = await client.request(method, path, headers=admin_headers, json={})
    assert allowed.status_code not in (401, 403), (method, path)


@pytest.mark.parametrize("method,path", DOCTOR_ONLY)
async def test_doctor_only_endpoints(client, make_user, auth_headers, method, path):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    admin, _ = await make_user(UserRole.ADMIN)

    anon = await client.request(method, path)
    assert anon.status_code == 401

    for user in (patient, admin):
        headers = await auth_headers(user)
        resp = await client.request(method, path, headers=headers)
        assert resp.status_code == 403, (method, path, user.role)

    doc_headers = await auth_headers(doctor)
    allowed = await client.request(method, path, headers=doc_headers)
    assert allowed.status_code not in (401, 403)


@pytest.mark.parametrize("method,path", PATIENT_ONLY)
async def test_patient_only_endpoints(client, make_user, auth_headers, method, path):
    patient, _ = await make_user(UserRole.PATIENT)
    doctor, _ = await make_user(UserRole.DOCTOR, verified=True)
    admin, _ = await make_user(UserRole.ADMIN)

    anon = await client.request(method, path)
    assert anon.status_code == 401

    for user in (doctor, admin):
        headers = await auth_headers(user)
        resp = await client.request(method, path, headers=headers)
        assert resp.status_code == 403, (method, path, user.role)

    pat_headers = await auth_headers(patient)
    allowed = await client.request(method, path, headers=pat_headers)
    assert allowed.status_code not in (401, 403)


async def test_out_of_scope_user_read_is_404(client, make_user, auth_headers):
    p1, _ = await make_user(UserRole.PATIENT)
    p2, _ = await make_user(UserRole.PATIENT)
    headers = await auth_headers(p1)
    resp = await client.get(f"/api/v1/users/{p2.id}", headers=headers)
    assert resp.status_code == 404


async def test_authenticated_self_read_ok(client, make_user, auth_headers):
    patient, _ = await make_user(UserRole.PATIENT)
    headers = await auth_headers(patient)
    resp = await client.get(f"/api/v1/users/{patient.id}", headers=headers)
    assert resp.status_code == 200
