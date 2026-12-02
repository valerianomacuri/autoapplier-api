from decimal import Decimal

from tests.integration.conftest import bearer, identity, login

from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary, SalaryPeriod

API = "/api/v1/jobs"


async def _two_users(fake_google, new_client):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    return a, b


async def test_jobs_require_auth(client):
    assert (await client.get(API)).status_code == 401
    assert (await client.get(f"{API}/companies")).status_code == 401


async def test_list_and_get_job(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(
        a["user"]["id"],
        modality=Modality.REMOTE,
        salary=Salary(
            min=Decimal(1000), max=Decimal(2000), currency="USD", period=SalaryPeriod.MONTH
        ),
    )
    r = await client.get(API, headers=bearer(a))
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == str(job.id)
    assert item["technologies"] == ["Python", "FastAPI"]
    assert item["salary"]["currency"] == "USD"
    assert {"rawDescription", "contactEmail", "createdAt", "updatedAt"} <= set(item)

    r = await client.get(f"{API}/{job.id}", headers=bearer(a))
    assert r.status_code == 200
    assert r.json()["rawDescription"] == "Descripción original"


async def test_list_filters_search_sort_and_pagination(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    uid = a["user"]["id"]
    await seed_job(uid, company="Acme", position="Backend", modality=Modality.REMOTE)
    await seed_job(
        uid, company="Globex", position="Frontend", technologies=["React"], modality=Modality.ONSITE
    )
    await seed_job(uid, company="Initech", position="Data", technologies=["Rust"])

    def names(r):
        return [i["company"] for i in r.json()["items"]]

    r = await client.get(API, params={"q": "react"}, headers=bearer(a))
    assert names(r) == ["Globex"]  # búsqueda en technologies, sin distinguir mayúsculas
    r = await client.get(API, params={"q": "back"}, headers=bearer(a))
    assert names(r) == ["Acme"]  # búsqueda en position
    r = await client.get(API, params={"q": "init"}, headers=bearer(a))
    assert names(r) == ["Initech"]  # búsqueda en company
    r = await client.get(API, params={"q": "%"}, headers=bearer(a))
    assert r.json()["total"] == 0  # comodines escapados
    r = await client.get(API, params={"modality": "onsite"}, headers=bearer(a))
    assert names(r) == ["Globex"]
    r = await client.get(API, params={"sort": "createdAt:asc"}, headers=bearer(a))
    assert names(r) == ["Acme", "Globex", "Initech"]
    r = await client.get(API, headers=bearer(a))
    assert names(r) == ["Initech", "Globex", "Acme"]
    r = await client.get(API, params={"limit": 1, "offset": 1}, headers=bearer(a))
    assert r.json()["total"] == 3
    assert names(r) == ["Globex"]
    r = await client.get(API, params={"modality": "nope"}, headers=bearer(a))
    assert r.status_code == 422


async def test_patch_job(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"])
    r = await client.patch(
        f"{API}/{job.id}",
        headers=bearer(a),
        json={
            "company": "  NewCo ",
            "technologies": ["go", "Go", " rust "],
            "modality": "hybrid",
            "salary": {"min": 10, "max": 20, "currency": "EUR", "period": "year"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["company"] == "NewCo"
    assert body["technologies"] == ["go", "rust"]
    assert body["modality"] == "hybrid"
    assert body["salary"]["period"] == "year"
    assert body["position"] == "Backend Engineer"  # no enviado → intacto
    assert body["updatedAt"] >= body["createdAt"]

    r = await client.patch(f"{API}/{job.id}", headers=bearer(a), json={"salary": None})
    assert r.json()["salary"] is None


async def test_patch_job_validation(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"])
    r = await client.patch(f"{API}/{job.id}", headers=bearer(a), json={"company": "   "})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = await client.patch(
        f"{API}/{job.id}", headers=bearer(a), json={"salary": {"min": 5, "max": 1}}
    )
    assert r.status_code == 400
    r = await client.patch(f"{API}/{job.id}", headers=bearer(a), json={"modality": "mars"})
    assert r.status_code == 422


async def test_delete_job(client, fake_google, new_client, seed_job):
    a, _ = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"])
    assert (await client.delete(f"{API}/{job.id}", headers=bearer(a))).status_code == 204
    r = await client.get(f"{API}/{job.id}", headers=bearer(a))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert (await client.delete(f"{API}/{job.id}", headers=bearer(a))).status_code == 404


async def test_companies_unique_sorted_and_scoped(client, fake_google, new_client, seed_job):
    a, b = await _two_users(fake_google, new_client)
    await seed_job(a["user"]["id"], company="Zeta")
    await seed_job(a["user"]["id"], company="Acme")
    await seed_job(a["user"]["id"], company="Acme")
    await seed_job(b["user"]["id"], company="Secret Inc")
    r = await client.get(f"{API}/companies", headers=bearer(a))
    assert r.status_code == 200
    assert r.json() == ["Acme", "Zeta"]


async def test_jobs_are_isolated_between_users(client, fake_google, new_client, seed_job):
    a, b = await _two_users(fake_google, new_client)
    job = await seed_job(a["user"]["id"])
    assert (await client.get(API, headers=bearer(b))).json() == {"items": [], "total": 0}
    assert (await client.get(f"{API}/{job.id}", headers=bearer(b))).status_code == 404
    r = await client.patch(f"{API}/{job.id}", headers=bearer(b), json={"company": "Hacked"})
    assert r.status_code == 404
    assert (await client.delete(f"{API}/{job.id}", headers=bearer(b))).status_code == 404
    # el dueño sigue viendo su JD intacta
    r = await client.get(f"{API}/{job.id}", headers=bearer(a))
    assert r.json()["company"] == "Acme"
