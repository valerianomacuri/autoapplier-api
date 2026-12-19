import hashlib
import math
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from tests.fake_email import FakeEmailGateway
from tests.fake_llm import FakeLlm, FakeModerator
from tests.fake_mailbox import FakeMailboxGateway

from autoapplier.application.dto.jobs import JobPostingInput
from autoapplier.application.ports.auth import GoogleIdentity
from autoapplier.application.use_cases.jobs.save_job_posting import SaveJobPosting
from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.db.repositories.auth_repositories import SqlUnitOfWork
from autoapplier.infrastructure.db.repositories.job_repository import SqlJobPostingRepository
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
    sub: str,
    email: str,
    *,
    refresh_token: str | None = "g-refresh",
    name: str = "Test",
    scopes: str = "openid email",
) -> GoogleIdentity:
    return GoogleIdentity(
        sub=sub,
        email=email,
        name=name,
        avatar_url=None,
        refresh_token=refresh_token,
        scopes=scopes,
    )


class FakeEmbedder:
    """Embedder determinista sin red: bolsa de palabras hasheada, normalizada."""

    def __init__(self, dim: int = 1536):
        self._dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        for token in re.findall(r"\w+", text.lower()):
            vec[int(hashlib.md5(token.encode()).hexdigest(), 16) % self._dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


@pytest.fixture
def fake_google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def fake_llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def fake_email() -> FakeEmailGateway:
    return FakeEmailGateway()


@pytest.fixture
def fake_mailbox() -> FakeMailboxGateway:
    return FakeMailboxGateway()


@pytest.fixture
def fake_moderator() -> FakeModerator:
    return FakeModerator()


@pytest.fixture
async def app(
    fake_google: FakeGoogle,
    fake_llm: FakeLlm,
    fake_email: FakeEmailGateway,
    fake_mailbox: FakeMailboxGateway,
    fake_moderator: FakeModerator,
    tmp_path,
):
    base = Settings()
    settings = base.model_copy(
        update={
            "database_url": base.database_url_test,
            "jwt_secret": "test-secret-test-secret-test-secret-0123456789",
            "fernet_key": Fernet.generate_key().decode(),
            "admin_emails": ADMIN_EMAIL,
            "app_env": "dev",
            "storage_dir": str(tmp_path / "storage"),
            "min_score": 0.0,
            "agent_retry_initial_interval_s": 0.01,  # reintentos de nodo sin esperas largas
            "rate_limit_chat_per_min": 1_000,  # los tests de límite lo bajan explícitamente
            "rate_limit_email_per_min": 1_000,
        }
    )
    application = create_app(
        settings,
        google=fake_google,
        embedder=FakeEmbedder(),
        llm=fake_llm,
        email_gateway=fake_email,
        mailbox_gateway=fake_mailbox,
        moderator=fake_moderator,
    )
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
def seed_job(app):
    """Crea una JD para un usuario con el caso de uso SaveJobPosting (no hay POST /jobs)."""

    async def make(user_id: str, **overrides) -> JobPosting:
        data = {
            "company": "Acme",
            "position": "Backend Engineer",
            "raw_description": "Descripción original",
            "technologies": ["Python", "FastAPI"],
        } | overrides
        async with app.state.sessionmaker() as session:
            use_case = SaveJobPosting(
                jobs=SqlJobPostingRepository(session),
                clock=app.state.clock,
                uow=SqlUnitOfWork(session),
            )
            return await use_case.execute(UUID(user_id), JobPostingInput(**data))

    return make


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
