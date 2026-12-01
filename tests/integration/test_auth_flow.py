from httpx import AsyncClient
from sqlalchemy import text
from tests.integration.conftest import ADMIN_EMAIL, FakeGoogle, bearer, identity, login

API = "/api/v1/auth"


async def test_login_creates_user_and_me(client: AsyncClient, fake_google: FakeGoogle):
    session = await login(client, fake_google, identity("sub-1", "ana@example.com"))
    assert session["expiresIn"] == 15 * 60
    assert session["user"]["role"] == "user"
    assert session["user"]["gmailConnected"] is True

    r = await client.get(f"{API}/me", headers=bearer(session))
    assert r.status_code == 200
    assert r.json()["email"] == "ana@example.com"
    assert set(r.json()) == {"id", "email", "name", "avatarUrl", "role", "gmailConnected"}


async def test_login_sets_pkce_and_secure_cookie_attributes(
    client: AsyncClient, fake_google: FakeGoogle
):
    fake_google.next_identity = identity("sub-1", "ana@example.com")
    r = await client.get(f"{API}/google/login")
    assert "code_challenge=" in r.headers["location"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "path=/api/v1/auth" in cookie


async def test_admin_email_gets_admin_role(client: AsyncClient, fake_google: FakeGoogle):
    session = await login(client, fake_google, identity("sub-a", ADMIN_EMAIL))
    assert session["user"]["role"] == "admin"


async def test_refresh_cookie_attributes(client: AsyncClient, fake_google: FakeGoogle):
    fake_google.next_identity = identity("sub-1", "ana@example.com")
    r = await client.get(f"{API}/google/login")
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get(f"{API}/google/callback", params={"code": "c", "state": state})
    cookie = r.headers["set-cookie"].lower()
    assert "aa_refresh=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/api/v1/auth" in cookie


async def test_callback_with_wrong_state_redirects_with_error(
    client: AsyncClient, fake_google: FakeGoogle
):
    fake_google.next_identity = identity("sub-1", "ana@example.com")
    await client.get(f"{API}/google/login")
    r = await client.get(f"{API}/google/callback", params={"code": "c", "state": "forged"})
    assert r.status_code == 302
    assert "error=invalid_state" in r.headers["location"]
    assert "aa_refresh" not in r.headers.get("set-cookie", "")


async def test_callback_without_state_cookie_fails(client: AsyncClient, fake_google: FakeGoogle):
    fake_google.next_identity = identity("sub-1", "ana@example.com")
    r = await client.get(f"{API}/google/callback", params={"code": "c", "state": "x"})
    assert r.status_code == 302
    assert "error=" in r.headers["location"]


async def test_refresh_rotates_token(client: AsyncClient, fake_google: FakeGoogle):
    await login(client, fake_google, identity("sub-1", "ana@example.com"))
    first = client.cookies["aa_refresh"]
    r = await client.post(f"{API}/refresh")
    assert r.status_code == 200
    assert client.cookies["aa_refresh"] != first


async def test_refresh_reuse_revokes_all_sessions(
    client: AsyncClient, fake_google: FakeGoogle, new_client
):
    await login(client, fake_google, identity("sub-1", "ana@example.com"))
    old = client.cookies["aa_refresh"]
    await client.post(f"{API}/refresh")  # rota; `old` queda revocado
    current = client.cookies["aa_refresh"]

    attacker = new_client()
    attacker.cookies.set("aa_refresh", old, path="/api/v1/auth")
    r = await attacker.post(f"{API}/refresh")
    assert r.status_code == 401

    # el refresh vigente también quedó revocado
    victim = new_client()
    victim.cookies.set("aa_refresh", current, path="/api/v1/auth")
    r = await victim.post(f"{API}/refresh")
    assert r.status_code == 401


async def test_refresh_without_cookie_is_401(client: AsyncClient):
    r = await client.post(f"{API}/refresh")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_logout_revokes_refresh(client: AsyncClient, fake_google: FakeGoogle, new_client):
    await login(client, fake_google, identity("sub-1", "ana@example.com"))
    token = client.cookies["aa_refresh"]
    r = await client.post(f"{API}/logout")
    assert r.status_code == 204

    other = new_client()
    other.cookies.set("aa_refresh", token, path="/api/v1/auth")
    assert (await other.post(f"{API}/refresh")).status_code == 401


async def test_me_requires_valid_token(client: AsyncClient):
    assert (await client.get(f"{API}/me")).status_code == 401
    r = await client.get(f"{API}/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_inactive_user_loses_access(client: AsyncClient, fake_google: FakeGoogle, app):
    session = await login(client, fake_google, identity("sub-1", "ana@example.com"))
    async with app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET is_active = false"))
    r = await client.get(f"{API}/me", headers=bearer(session))
    assert r.status_code == 401
    assert (await client.post(f"{API}/refresh")).status_code == 401


async def test_role_is_read_from_db_not_token(client: AsyncClient, fake_google: FakeGoogle, app):
    session = await login(client, fake_google, identity("sub-1", "ana@example.com"))
    async with app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET role = 'admin'"))
    r = await client.get(f"{API}/me", headers=bearer(session))
    assert r.json()["role"] == "admin"


async def test_google_refresh_token_stored_encrypted(
    client: AsyncClient, fake_google: FakeGoogle, app
):
    await login(
        client, fake_google, identity("sub-1", "ana@example.com", refresh_token="secret-rt")
    )
    async with app.state.engine.connect() as conn:
        stored = (
            await conn.execute(text("SELECT refresh_token_encrypted FROM google_credentials"))
        ).scalar_one()
    assert stored != "secret-rt"
    assert app.state.cipher.decrypt(stored) == "secret-rt"


async def test_login_without_google_refresh_token_means_gmail_not_connected(
    client: AsyncClient, fake_google: FakeGoogle
):
    session = await login(
        client, fake_google, identity("sub-1", "ana@example.com", refresh_token=None)
    )
    assert session["user"]["gmailConnected"] is False


async def test_reconnect_forces_consent(client: AsyncClient, fake_google: FakeGoogle):
    await client.get(f"{API}/google/login", params={"reconnect": "true"})
    assert fake_google.last_force_consent is True
    await client.get(f"{API}/google/login")
    assert fake_google.last_force_consent is False
