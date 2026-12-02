from datetime import UTC, datetime, timedelta

from tests.integration.conftest import bearer, identity, login

API = "/api/v1/interviews"


def _when(**delta) -> str:
    return (datetime.now(UTC) + timedelta(**delta)).isoformat()


async def _two_users(fake_google, new_client):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    return a, b


async def _create(client, session, **overrides):
    body = {"companyName": "Acme", "scheduledAt": _when(days=2), "type": "hr"} | overrides
    r = await client.post(API, headers=bearer(session), json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_requires_auth(client):
    assert (await client.get(API)).status_code == 401


async def test_create_and_derived_status(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    future = await _create(client, a, scheduledAt=_when(days=1))
    past = await _create(client, a, scheduledAt=_when(days=-1), type="live_coding")
    assert future["status"] == "upcoming"
    assert past["status"] == "past"
    assert future["jobPostingId"] is None
    assert {"id", "companyName", "scheduledAt", "type", "jobUrl", "createdAt", "updatedAt"} <= set(
        future
    )


async def test_list_status_order_and_type_filter(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    soon = await _create(client, a, companyName="Soon", scheduledAt=_when(days=1))
    later = await _create(
        client, a, companyName="Later", scheduledAt=_when(days=5), type="cultural"
    )
    old = await _create(client, a, companyName="Old", scheduledAt=_when(days=-5))
    older = await _create(client, a, companyName="Older", scheduledAt=_when(days=-9))

    def ids(r):
        return [i["id"] for i in r.json()]

    r = await client.get(API, params={"status": "upcoming"}, headers=bearer(a))
    assert ids(r) == [soon["id"], later["id"]]  # asc
    r = await client.get(API, params={"status": "past"}, headers=bearer(a))
    assert ids(r) == [old["id"], older["id"]]  # desc
    r = await client.get(API, headers=bearer(a))
    assert len(r.json()) == 4
    r = await client.get(API, params={"type": "cultural"}, headers=bearer(a))
    assert ids(r) == [later["id"]]
    r = await client.get(API, params={"status": "weird"}, headers=bearer(a))
    assert r.status_code == 422


async def test_create_copies_company_and_url_from_job(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"], company="Globex", url="https://globex.example/job/1")
    r = await client.post(
        API,
        headers=bearer(a),
        json={"jobPostingId": str(job.id), "scheduledAt": _when(days=1), "type": "system_design"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["companyName"] == "Globex"
    assert body["jobUrl"] == "https://globex.example/job/1"
    assert body["jobPostingId"] == str(job.id)

    # valores explícitos tienen prioridad sobre los de la JD
    r = await client.post(
        API,
        headers=bearer(a),
        json={
            "jobPostingId": str(job.id),
            "companyName": "Mi nombre",
            "jobUrl": "https://other.example",
            "scheduledAt": _when(days=1),
            "type": "hr",
        },
    )
    assert r.json()["companyName"] == "Mi nombre"
    assert r.json()["jobUrl"] == "https://other.example"


async def test_create_validation(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    # sin companyName ni jobPostingId
    r = await client.post(API, headers=bearer(a), json={"scheduledAt": _when(days=1), "type": "hr"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    # fecha sin zona horaria
    r = await client.post(
        API,
        headers=bearer(a),
        json={"companyName": "X", "scheduledAt": "2026-12-25T10:00:00", "type": "hr"},
    )
    assert r.status_code == 400
    # tipo inválido
    r = await client.post(
        API,
        headers=bearer(a),
        json={"companyName": "X", "scheduledAt": _when(days=1), "type": "karaoke"},
    )
    assert r.status_code == 422


async def test_create_with_unknown_job_is_404(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.post(
        API,
        headers=bearer(a),
        json={
            "jobPostingId": "00000000-0000-0000-0000-000000000000",
            "scheduledAt": _when(days=1),
            "type": "hr",
        },
    )
    assert r.status_code == 404


async def test_patch_interview(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    iv = await _create(client, a)
    r = await client.patch(
        f"{API}/{iv['id']}",
        headers=bearer(a),
        json={"type": "algorithms", "scheduledAt": _when(days=-2)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "algorithms"
    assert body["status"] == "past"  # derivado tras mover la fecha al pasado
    assert body["companyName"] == "Acme"  # no enviado → intacto

    job = await seed_job(a["user"]["id"], company="Globex", url="https://globex.example/j")
    r = await client.patch(
        f"{API}/{iv['id']}", headers=bearer(a), json={"jobPostingId": str(job.id)}
    )
    assert r.json()["jobPostingId"] == str(job.id)
    assert r.json()["jobUrl"] == "https://globex.example/j"

    r = await client.patch(f"{API}/{iv['id']}", headers=bearer(a), json={"jobUrl": None})
    assert r.status_code == 200
    assert r.json()["jobUrl"] is None

    r = await client.patch(f"{API}/{iv['id']}", headers=bearer(a), json={"companyName": "  "})
    assert r.status_code == 400
    r = await client.patch(
        f"{API}/{iv['id']}", headers=bearer(a), json={"scheduledAt": "2026-12-25T10:00:00"}
    )
    assert r.status_code == 400


async def test_deleting_job_keeps_interview(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"], company="Globex")
    iv = await _create(client, a, companyName=None, jobPostingId=str(job.id))
    await client.delete(f"/api/v1/jobs/{job.id}", headers=bearer(a))
    r = await client.get(API, headers=bearer(a))
    assert r.json()[0]["id"] == iv["id"]
    assert r.json()[0]["jobPostingId"] is None  # on delete set null
    assert r.json()[0]["companyName"] == "Globex"


async def test_delete_interview(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    iv = await _create(client, a)
    assert (await client.delete(f"{API}/{iv['id']}", headers=bearer(a))).status_code == 204
    assert (await client.get(API, headers=bearer(a))).json() == []
    r = await client.delete(f"{API}/{iv['id']}", headers=bearer(a))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "INTERVIEW_NOT_FOUND"


async def test_interviews_are_isolated_between_users(client, fake_google, new_client, seed_job):
    a, b = await _two_users(fake_google, new_client)
    iv = await _create(client, a)
    assert (await client.get(API, headers=bearer(b))).json() == []
    r = await client.patch(f"{API}/{iv['id']}", headers=bearer(b), json={"type": "cultural"})
    assert r.status_code == 404
    assert (await client.delete(f"{API}/{iv['id']}", headers=bearer(b))).status_code == 404
    # no se puede enlazar una JD ajena
    foreign = await seed_job(a["user"]["id"])
    r = await client.post(
        API,
        headers=bearer(b),
        json={"jobPostingId": str(foreign.id), "scheduledAt": _when(days=1), "type": "hr"},
    )
    assert r.status_code == 404
    mine = await _create(client, b)
    r = await client.patch(
        f"{API}/{mine['id']}", headers=bearer(b), json={"jobPostingId": str(foreign.id)}
    )
    assert r.status_code == 404
    assert (await client.get(API, headers=bearer(a))).json()[0]["type"] == "hr"
