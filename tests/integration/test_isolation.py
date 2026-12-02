"""Usuario A no puede leer/editar/borrar recursos de B en ningún endpoint (parametrizado)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from tests.file_factories import make_pdf
from tests.integration.conftest import bearer, identity, login

API = "/api/v1"

# (método, plantilla de ruta, cuerpo JSON). `{job}`, `{interview}`, `{doc}`, `{conv}` son ids de A.
FOREIGN_RESOURCE_CALLS = [
    ("GET", "/jobs/{job}", None),
    ("PATCH", "/jobs/{job}", {"company": "Hackeada"}),
    ("DELETE", "/jobs/{job}", None),
    ("PATCH", "/interviews/{interview}", {"companyName": "Hackeada"}),
    ("DELETE", "/interviews/{interview}", None),
    ("GET", "/knowledge/documents/{doc}", None),
    ("DELETE", "/knowledge/documents/{doc}", None),
    ("GET", "/chat/conversations/{conv}/messages", None),
    ("PATCH", "/chat/conversations/{conv}", {"title": "Hackeada"}),
    ("DELETE", "/chat/conversations/{conv}", None),
    ("POST", "/chat/conversations/{conv}/messages", {"content": "hola"}),
    ("POST", "/chat/conversations/{conv}/resume", {"interruptId": "x", "decision": "reject"}),
]

# listados que B nunca debe ver con datos de A
LISTINGS = [
    ("/jobs", lambda body: body["items"]),
    ("/jobs/companies", lambda body: body),
    ("/interviews", lambda body: body),
    ("/knowledge/documents", lambda body: body),
    ("/chat/conversations", lambda body: body),
    ("/applications/days", lambda body: body),
]


@pytest.fixture
async def world(client, fake_google, new_client, seed_job):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    job = await seed_job(a["user"]["id"])
    r = await client.post(
        f"{API}/interviews",
        headers=bearer(a),
        json={
            "companyName": "Acme",
            "scheduledAt": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
            "type": "hr",
        },
    )
    assert r.status_code == 201, r.text
    interview = r.json()["id"]
    r = await client.post(
        f"{API}/knowledge/documents",
        headers=bearer(a),
        files={"file": ("cv.pdf", make_pdf(["Experiencia con Python"]), "application/pdf")},
        data={"kind": "cv"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()["id"]
    r = await client.post(f"{API}/chat/conversations", headers=bearer(a), json={})
    assert r.status_code == 201, r.text
    conv = r.json()["id"]
    r = await client.post(
        f"{API}/applications/days/add",
        headers=bearer(a),
        json={"amount": 2, "day": datetime.now(UTC).date().isoformat()},
    )
    return {
        "a": a,
        "b": b,
        "ids": {"job": str(job.id), "interview": interview, "doc": doc, "conv": conv},
    }


@pytest.mark.parametrize(("method", "path", "body"), FOREIGN_RESOURCE_CALLS)
async def test_foreign_resource_is_404_and_untouched(client, world, method, path, body):
    r = await client.request(
        method, API + path.format(**world["ids"]), headers=bearer(world["b"]), json=body
    )
    assert r.status_code == 404, (method, path, r.text)
    assert r.json()["error"]["code"].endswith("NOT_FOUND")

    # el dueño sigue viendo todo intacto (nada se borró ni se editó)
    owner = bearer(world["a"])
    ids = world["ids"]
    assert (await client.get(f"{API}/jobs/{ids['job']}", headers=owner)).json()["company"] == "Acme"
    assert (
        await client.get(f"{API}/knowledge/documents/{ids['doc']}", headers=owner)
    ).status_code == 200
    assert (await client.get(f"{API}/chat/conversations", headers=owner)).json()[0]["title"] != (
        "Hackeada"
    )
    interviews = (await client.get(f"{API}/interviews", headers=owner)).json()
    assert [i["companyName"] for i in interviews] == ["Acme"]


@pytest.mark.parametrize(("path", "items"), LISTINGS)
async def test_listings_never_include_other_users_data(client, world, path, items):
    mine = items((await client.get(API + path, headers=bearer(world["a"]))).json())
    theirs = items((await client.get(API + path, headers=bearer(world["b"]))).json())
    assert mine, f"{path}: el fixture de A debería tener datos"
    assert theirs == []


async def test_nonexistent_ids_look_the_same_as_foreign_ones(client, world):
    """404 idéntico para «no existe» y «es de otro»: no se filtra la existencia del recurso."""
    foreign = await client.get(f"{API}/jobs/{world['ids']['job']}", headers=bearer(world["b"]))
    missing = await client.get(f"{API}/jobs/{uuid4()}", headers=bearer(world["b"]))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["code"] == missing.json()["error"]["code"]
