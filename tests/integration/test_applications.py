from tests.integration.conftest import bearer, identity, login

API = "/api/v1/applications/days"


async def _two_users(fake_google, new_client):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    return a, b


async def test_requires_auth(client):
    assert (await client.get(API)).status_code == 401
    assert (
        await client.post(f"{API}/add", json={"day": "2026-01-01", "amount": 1})
    ).status_code == 401


async def test_add_creates_then_sums(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.post(f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": 3})
    assert r.status_code == 200
    assert r.json()["day"] == "2026-11-24"
    assert r.json()["count"] == 3
    assert "updatedAt" in r.json()
    r = await client.post(f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": 4})
    assert r.json()["count"] == 7


async def test_add_amount_limits(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    for amount in (0, -1, 101):
        r = await client.post(
            f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": amount}
        )
        assert r.status_code == 422, amount
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = await client.post(
        f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": 100}
    )
    assert r.status_code == 200


async def test_put_sets_value_and_upserts(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": 5})
    assert r.status_code == 200
    assert r.json()["count"] == 5
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": 2})
    assert r.json()["count"] == 2  # fija, no suma
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": 0})
    assert r.status_code == 200
    assert r.json()["count"] == 0
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": 1000})
    assert r.status_code == 200
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": 1001})
    assert r.status_code == 422
    r = await client.put(f"{API}/2026-11-20", headers=bearer(a), json={"count": -1})
    assert r.status_code == 422
    r = await client.put(f"{API}/not-a-date", headers=bearer(a), json={"count": 1})
    assert r.status_code == 422


async def test_list_orders_desc_and_filters_range(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    for day in ("2026-11-01", "2026-11-15", "2026-11-30"):
        await client.post(f"{API}/add", headers=bearer(a), json={"day": day, "amount": 1})
    r = await client.get(API, headers=bearer(a))
    assert [d["day"] for d in r.json()] == ["2026-11-30", "2026-11-15", "2026-11-01"]
    r = await client.get(API, params={"from": "2026-11-10", "to": "2026-11-30"}, headers=bearer(a))
    assert [d["day"] for d in r.json()] == ["2026-11-30", "2026-11-15"]
    r = await client.get(API, params={"from": "2026-11-16"}, headers=bearer(a))
    assert [d["day"] for d in r.json()] == ["2026-11-30"]
    r = await client.get(API, params={"from": "2026-12-01", "to": "2026-11-01"}, headers=bearer(a))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_delete_day(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    await client.post(f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": 2})
    assert (await client.delete(f"{API}/2026-11-24", headers=bearer(a))).status_code == 204
    assert (await client.get(API, headers=bearer(a))).json() == []
    assert (await client.delete(f"{API}/2026-11-24", headers=bearer(a))).status_code == 404


async def test_days_are_isolated_between_users(client, fake_google, new_client):
    a, b = await _two_users(fake_google, new_client)
    await client.post(f"{API}/add", headers=bearer(a), json={"day": "2026-11-24", "amount": 5})
    # el mismo día en otro usuario es una fila independiente
    r = await client.post(f"{API}/add", headers=bearer(b), json={"day": "2026-11-24", "amount": 1})
    assert r.json()["count"] == 1
    assert (await client.get(API, headers=bearer(a))).json()[0]["count"] == 5
    # borrar/editar solo afecta al propio usuario
    assert (await client.delete(f"{API}/2026-11-23", headers=bearer(b))).status_code == 404
    await client.put(f"{API}/2026-11-24", headers=bearer(b), json={"count": 9})
    assert (await client.get(API, headers=bearer(a))).json()[0]["count"] == 5
    await client.delete(f"{API}/2026-11-24", headers=bearer(b))
    assert len((await client.get(API, headers=bearer(a))).json()) == 1
