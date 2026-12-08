"""Authentication flow tests (A1-A8)."""

from __future__ import annotations

from app.models.enums import UserRole

PATIENT_REG = {
    "email": "patient@example.com",
    "password": "Password123",
    "full_name": "Pat Patient",
    "role": "patient",
}
DOCTOR_REG = {
    "email": "doctor@example.com",
    "password": "Password123",
    "full_name": "Doc Doctor",
    "role": "doctor",
    "license_number": "LIC-999",
}


async def test_register_patient(client):
    resp = await client.post("/api/v1/auth/register", json=PATIENT_REG)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["role"] == "patient"
    assert body["is_verified"] is True
    assert "hashed_password" not in body


async def test_register_doctor_unverified(client):
    resp = await client.post("/api/v1/auth/register", json=DOCTOR_REG)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["role"] == "doctor"
    assert body["is_verified"] is False
    assert body["license_number"] == "LIC-999"


async def test_register_doctor_requires_license(client):
    payload = {**DOCTOR_REG}
    payload.pop("license_number")
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "VALIDATION_ERROR"


async def test_register_duplicate_email_case_insensitive(client):
    await client.post("/api/v1/auth/register", json=PATIENT_REG)
    dup = {**PATIENT_REG, "email": "PATIENT@EXAMPLE.COM"}
    resp = await client.post("/api/v1/auth/register", json=dup)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "EMAIL_ALREADY_REGISTERED"


async def test_register_weak_password(client):
    payload = {**PATIENT_REG, "email": "weak@example.com", "password": "short"}
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 422


async def test_register_overlong_password(client):
    payload = {
        **PATIENT_REG,
        "email": "long@example.com",
        "password": "a1" + "x" * 80,
    }
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 422


async def test_register_admin_self_rejected(client):
    payload = {**PATIENT_REG, "email": "admin2@example.com", "role": "admin"}
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 422


async def test_login_success(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    resp = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["user"]["email"] == user.email


async def test_login_wrong_password_and_unknown_identical(client, make_user):
    user, _ = await make_user(UserRole.PATIENT)
    wrong = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": "Nope12345"}
    )
    unknown = await client.post(
        "/api/v1/auth/login",
        json={"email": "ghost@example.com", "password": "Nope12345"},
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error_code"] == unknown.json()["error_code"] == "INVALID_CREDENTIALS"
    assert wrong.json()["message"] == unknown.json()["message"]


async def test_login_disabled_account(client, make_user):
    user, password = await make_user(UserRole.PATIENT, active=False)
    resp = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    assert resp.status_code == 403
    assert resp.json()["error_code"] == "ACCOUNT_DISABLED"


async def test_token_form_login(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    resp = await client.post(
        "/api/v1/auth/token",
        data={"username": user.email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["access_token"]


async def test_refresh_rotation(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    old_refresh = login.json()["refresh_token"]
    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert resp.status_code == 200, resp.text
    new_refresh = resp.json()["refresh_token"]
    assert new_refresh != old_refresh


async def test_refresh_reuse_detection(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    old_refresh = login.json()["refresh_token"]
    rotated = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    )
    new_refresh = rotated.json()["refresh_token"]

    # Replaying the old (now revoked) token must fail and revoke the family.
    replay = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert replay.status_code == 401
    assert replay.json()["error_code"] == "INVALID_TOKEN"

    # The new refresh token is now also revoked.
    after = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_refresh}
    )
    assert after.status_code == 401


async def test_expired_access_token(client, make_user, monkeypatch):
    from datetime import timedelta

    import app.core.security as security

    user, password = await make_user(UserRole.PATIENT)
    orig = security._create_token

    def _expired(subject, role, token_type, delta):
        if token_type == "access":
            delta = timedelta(seconds=-5)
        return orig(subject, role, token_type, delta)

    monkeypatch.setattr(security, "_create_token", _expired)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    access = login.json()["access_token"]
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"}
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "TOKEN_EXPIRED"


async def test_refresh_token_used_as_access(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    refresh = login.json()["refresh_token"]
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh}"}
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "INVALID_TOKEN"


async def test_logout_idempotent(client, make_user, auth_headers):
    user, password = await make_user(UserRole.PATIENT)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    refresh = login.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    first = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": refresh}, headers=headers
    )
    assert first.status_code == 204
    second = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": refresh}, headers=headers
    )
    assert second.status_code == 204


async def test_validate(client, make_user, auth_headers):
    user, _ = await make_user(UserRole.PATIENT)
    headers = await auth_headers(user)
    resp = await client.get("/api/v1/auth/validate", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is True
    assert body["user_id"] == str(user.id)
    assert body["role"] == "patient"


async def test_me(client, make_user, auth_headers):
    user, _ = await make_user(UserRole.PATIENT)
    headers = await auth_headers(user)
    resp = await client.get("/api/v1/auth/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == user.email


async def test_change_password(client, make_user):
    user, password = await make_user(UserRole.PATIENT)
    login = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    refresh = login.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    wrong = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "Wrong12345", "new_password": "NewPass123"},
        headers=headers,
    )
    assert wrong.status_code == 400
    assert wrong.json()["error_code"] == "WRONG_PASSWORD"

    ok = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": password, "new_password": "NewPass123"},
        headers=headers,
    )
    assert ok.status_code == 204

    # Old refresh tokens are revoked.
    reused = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh}
    )
    assert reused.status_code == 401

    # Login with the new password works.
    relogin = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": "NewPass123"}
    )
    assert relogin.status_code == 200


async def test_missing_auth_header(client):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "NOT_AUTHENTICATED"
