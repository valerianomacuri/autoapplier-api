import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from autoapplier.domain import errors
from autoapplier.infrastructure.http.error_handlers import register_error_handlers
from autoapplier.infrastructure.observability.request_id import RequestIdMiddleware


@pytest.fixture
def client() -> AsyncClient:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    @app.get("/nf")
    async def nf():
        raise errors.NotFound("no existe", code="JOB_NOT_FOUND")

    @app.get("/conflict")
    async def conflict():
        raise errors.Conflict(code="LAST_ADMIN")

    @app.get("/boom")
    async def boom():
        raise RuntimeError("secreto")

    @app.get("/q")
    async def q(n: int):
        return n

    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    )


async def test_domain_error_format(client: AsyncClient):
    r = await client.get("/nf", headers={"X-Request-ID": "abc"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {
            "code": "JOB_NOT_FOUND",
            "message": "no existe",
            "details": {},
            "requestId": "abc",
        }
    }
    assert r.headers["x-request-id"] == "abc"


async def test_conflict_maps_to_409(client: AsyncClient):
    r = await client.get("/conflict")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "LAST_ADMIN"


async def test_request_validation_is_rewritten(client: AsyncClient):
    r = await client.get("/q", params={"n": "x"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert body["requestId"]


async def test_unhandled_does_not_leak(client: AsyncClient):
    r = await client.get("/boom")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secreto" not in r.text
