import os
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from autoapplier.application.ports.auth import GoogleIdentity
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.main import create_app

ADMIN_EMAIL = "boss@example.com"


@pytest.fixture(scope="session", autouse=True)
def _migrated_test_db() -> None:
    url = Settings().database_url_test
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
    )


@dataclass
class FakeGoogle:
    """GoogleIdentityProvider falso: devuelve la identidad configurada en `next_identity`."""

    next_identity: GoogleIdentity | None = None
    verifiers: list[str] = field(default_factory=list)
    last_force_consent: bool | None = None

    def build_authorization_url(
        self, *, state: str, code_challenge: str, force_consent: bool
    ) -> str:
        self.last_force_consent = force_consent
        return f"https://accounts.example/auth?state={state}&code_challenge={code_challenge}"

    async def exchange_code(self, *, code: str, code_verifier: str) -> GoogleIdentity:
        assert self.next_identity is not None
        self.verifiers.append(code_verifier)
        return self.next_identity


def identity(
    sub: str, email: str, *, refresh_token: str | None = "g-refresh", name: str = "Test"
) -> GoogleIdentity:
    return GoogleIdentity(
        sub=sub,
        email=email,
        name=name,
        avatar_url=None,
        refresh_token=refresh_token,
        scopes="openid email",
    )


@pytest.fixture
def fake_google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
async def app(fake_google: FakeGoogle):
    base = Settings()
    settings = base.model_copy(
        update={
            "database_url": base.database_url_test,
            "jwt_secret": "test-secret-test-secret-test-secret-0123456789",
            "fernet_key": Fernet.generate_key().decode(),
            "admin_emails": ADMIN_EMAIL,
            "app_env": "dev",
        }
    )
    application = create_app(settings, google=fake_google)
    async with application.router.lifespan_context(application):
        async with application.state.engine.begin() as conn:
            await conn.execute(text("TRUNCATE users CASCADE"))
        yield application


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


async def login(client: AsyncClient, google: FakeGoogle, ident: GoogleIdentity) -> dict:
    """Recorre login → callback → refresh con un cliente nuevo. Devuelve la sesión."""
    google.next_identity = ident
    r = await client.get("/api/v1/auth/google/login")
    assert r.status_code == 302
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})
    assert r.status_code == 302
    assert r.headers["location"].endswith("/auth/callback")
    r = await client.post("/api/v1/auth/refresh")
    assert r.status_code == 200, r.text
    return r.json()


def bearer(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['accessToken']}"}


@pytest.fixture
async def new_client(app):
    """Fábrica de clientes independientes (cada uno con su propio cookie jar)."""
    clients: list[AsyncClient] = []

    def make() -> AsyncClient:
        c = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()
