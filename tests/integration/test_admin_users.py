from httpx import AsyncClient
from tests.integration.conftest import ADMIN_EMAIL, FakeGoogle, bearer, identity, login


async def _two_sessions(client: AsyncClient, google: FakeGoogle, new_client):
    admin_client = new_client()
    admin = await login(admin_client, google, identity("sub-admin", ADMIN_EMAIL))
    user_client = new_client()
    user = await login(user_client, google, identity("sub-user", "ana@example.com"))
    return admin, user


async def test_user_cannot_access_admin_routes(client, fake_google, new_client):
    admin, user = await _two_sessions(client, fake_google, new_client)
    r = await client.get("/api/v1/admin/users", headers=bearer(user))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"
    r = await client.patch(
        f"/api/v1/admin/users/{admin['user']['id']}", headers=bearer(user), json={"role": "user"}
    )
    assert r.status_code == 403


async def test_admin_routes_require_auth(client: AsyncClient):
    assert (await client.get("/api/v1/admin/users")).status_code == 401


async def test_admin_lists_users_paginated(client, fake_google, new_client):
    admin, _ = await _two_sessions(client, fake_google, new_client)
    r = await client.get("/api/v1/admin/users?limit=1", headers=bearer(admin))
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert len(body["items"]) == 1
    assert {"isActive", "createdAt", "gmailConnected", "role"} <= set(body["items"][0])


async def test_admin_changes_role_and_effect_is_immediate(client, fake_google, new_client):
    admin, user = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        f"/api/v1/admin/users/{user['user']['id']}", headers=bearer(admin), json={"role": "admin"}
    )
    assert r.status_code == 200
    assert r.json()["role"] == "admin"
    # el mismo access token del usuario ahora tiene permisos de admin
    r = await client.get("/api/v1/admin/users", headers=bearer(user))
    assert r.status_code == 200


async def test_admin_deactivates_user(client, fake_google, new_client):
    admin, user = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        f"/api/v1/admin/users/{user['user']['id']}",
        headers=bearer(admin),
        json={"isActive": False},
    )
    assert r.status_code == 200
    assert r.json()["isActive"] is False
    assert (await client.get("/api/v1/auth/me", headers=bearer(user))).status_code == 401


async def test_last_admin_cannot_demote_self(client, fake_google, new_client):
    admin, _ = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        f"/api/v1/admin/users/{admin['user']['id']}", headers=bearer(admin), json={"role": "user"}
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "LAST_ADMIN"


async def test_last_admin_cannot_deactivate_self(client, fake_google, new_client):
    admin, _ = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        f"/api/v1/admin/users/{admin['user']['id']}",
        headers=bearer(admin),
        json={"isActive": False},
    )
    assert r.status_code == 409


async def test_admin_can_demote_self_when_another_admin_exists(client, fake_google, new_client):
    admin, user = await _two_sessions(client, fake_google, new_client)
    await client.patch(
        f"/api/v1/admin/users/{user['user']['id']}", headers=bearer(admin), json={"role": "admin"}
    )
    r = await client.patch(
        f"/api/v1/admin/users/{admin['user']['id']}", headers=bearer(admin), json={"role": "user"}
    )
    assert r.status_code == 200


async def test_patch_unknown_user_is_404(client, fake_google, new_client):
    admin, _ = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        "/api/v1/admin/users/00000000-0000-0000-0000-000000000000",
        headers=bearer(admin),
        json={"role": "user"},
    )
    assert r.status_code == 404


async def test_patch_invalid_role_is_422_in_error_format(client, fake_google, new_client):
    admin, user = await _two_sessions(client, fake_google, new_client)
    r = await client.patch(
        f"/api/v1/admin/users/{user['user']['id']}", headers=bearer(admin), json={"role": "root"}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
