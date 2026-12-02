from uuid import uuid4

from tests.fake_llm import route
from tests.integration.conftest import bearer, identity, login
from tests.integration.test_chat import _new_conversation, _two_users

BODY = {
    "to": ["jobs@acme.io"],
    "subject": "Backend Engineer en Acme",
    "body": "Hola, me interesa la posición y tengo experiencia relevante.",
}


async def test_security_headers_on_every_response(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    for response in (
        await client.get("/health/live"),
        await client.get("/api/v1/auth/me", headers=bearer(a)),
        await client.get("/api/v1/auth/me"),  # 401
        await client.get(f"/api/v1/jobs/{uuid4()}", headers=bearer(a)),  # 404
    ):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "strict-transport-security" not in response.headers  # solo fuera de dev


async def test_chat_messages_are_rate_limited_per_user(
    client, fake_google, new_client, app, fake_llm
):
    app.state.settings.rate_limit_chat_per_min = 2
    fake_llm.routes = [route("out_of_scope")]
    a, b = await _two_users(fake_google, new_client)
    conv_a = await _new_conversation(client, a)
    conv_b = await _new_conversation(client, b)
    url = "/api/v1/chat/conversations/{}/messages"

    for _ in range(2):
        r = await client.post(url.format(conv_a), headers=bearer(a), json={"content": "hola"})
        assert r.status_code == 200
    r = await client.post(url.format(conv_a), headers=bearer(a), json={"content": "hola"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["retry-after"]) >= 1
    assert r.json()["error"]["details"]["retryAfterS"] >= 1

    # el límite es por usuario: B no se ve afectado
    r = await client.post(url.format(conv_b), headers=bearer(b), json={"content": "hola"})
    assert r.status_code == 200


async def test_resume_shares_the_chat_bucket(client, fake_google, new_client, app):
    app.state.settings.rate_limit_chat_per_min = 1
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    body = {"interruptId": "x", "decision": "reject"}
    first = await client.post(
        f"/api/v1/chat/conversations/{conv}/resume", headers=bearer(a), json=body
    )
    assert first.status_code == 409  # pasó el límite; no hay interrupt pendiente
    second = await client.post(
        f"/api/v1/chat/conversations/{conv}/resume", headers=bearer(a), json=body
    )
    assert second.status_code == 429


async def test_email_send_is_rate_limited(client, fake_google, new_client, app):
    app.state.settings.rate_limit_email_per_min = 2
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    for _ in range(2):
        r = await client.post(
            "/api/v1/email/send", headers={**bearer(a), "Idempotency-Key": str(uuid4())}, json=BODY
        )
        assert r.status_code == 200, r.text
    r = await client.post(
        "/api/v1/email/send", headers={**bearer(a), "Idempotency-Key": str(uuid4())}, json=BODY
    )
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
