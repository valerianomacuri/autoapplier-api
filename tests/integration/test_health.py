import pytest
from httpx import ASGITransport, AsyncClient

from autoapplier.infrastructure.config.settings import Settings
from autoapplier.main import create_app


@pytest.fixture
async def client():
    base = Settings()
    app = create_app(base.model_copy(update={"database_url": base.database_url_test}))
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as c:
            yield c


async def test_live(client: AsyncClient):
    r = await client.get("/health/live")
    assert r.status_code == 200
    assert "x-request-id" in r.headers


async def test_ready_with_db_and_vector(client: AsyncClient):
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["db"] is True


async def test_ready_503_when_db_down():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://x:x@127.0.0.1:1/none?connect_timeout=1",
    )
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://t") as c,
    ):
        r = await c.get("/health/ready")
    assert r.status_code == 503
