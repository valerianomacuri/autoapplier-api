import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from autoapplier.application.ports.auth import Clock, GoogleIdentityProvider
from autoapplier.application.ports.email_gateway import EmailGateway
from autoapplier.application.ports.knowledge import Embedder
from autoapplier.application.ports.mailbox_gateway import MailboxGateway
from autoapplier.infrastructure.agent.artifact_store import StoreMessageArtifacts
from autoapplier.infrastructure.agent.checkpointer import create_checkpointer, create_store
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.graph import PROMPT_VERSIONS, build_graph
from autoapplier.infrastructure.agent.guardrails.moderation import Moderator, OpenAiModerator
from autoapplier.infrastructure.agent.guardrails.output import OutgoingEmailGuard
from autoapplier.infrastructure.agent.runner import LangGraphAgentRunner
from autoapplier.infrastructure.auth.clock import SystemClock
from autoapplier.infrastructure.auth.fernet_cipher import FernetCipher
from autoapplier.infrastructure.auth.google_credentials_store import GoogleCredentialsStore
from autoapplier.infrastructure.auth.google_oauth import GoogleOAuthProvider
from autoapplier.infrastructure.auth.jwt_service import JwtTokenService
from autoapplier.infrastructure.config.settings import Settings, get_settings
from autoapplier.infrastructure.db.engine import create_engine
from autoapplier.infrastructure.db.session import create_sessionmaker
from autoapplier.infrastructure.gmail.gmail_api_gateway import GmailApiGateway
from autoapplier.infrastructure.gmail.gmail_mcp_gateway import GmailMcpGateway
from autoapplier.infrastructure.http.error_handlers import register_error_handlers
from autoapplier.infrastructure.http.rate_limit import RateLimiter
from autoapplier.infrastructure.http.routers import (
    admin,
    applications,
    auth,
    chat,
    dashboard,
    email,
    health,
    interviews,
    jobs,
    knowledge,
)
from autoapplier.infrastructure.http.security_headers import SecurityHeadersMiddleware
from autoapplier.infrastructure.llm.factory import LlmProvider, OpenAiLlmProvider
from autoapplier.infrastructure.observability.logging import configure_logging
from autoapplier.infrastructure.observability.request_id import RequestIdMiddleware
from autoapplier.infrastructure.observability.tracing import configure_tracing
from autoapplier.infrastructure.rag.chunker import TiktokenChunker
from autoapplier.infrastructure.rag.embedder import OpenAIEmbedder
from autoapplier.infrastructure.rag.parsers import DefaultDocumentParser
from autoapplier.infrastructure.storage.local_file_storage import LocalFileStorage

API_PREFIX = "/api/v1"

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    google: GoogleIdentityProvider | None = None,
    clock: Clock | None = None,
    embedder: Embedder | None = None,
    llm: LlmProvider | None = None,
    email_gateway: EmailGateway | None = None,
    mailbox_gateway: MailboxGateway | None = None,
    moderator: Moderator | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    configure_tracing(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.database_url)
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.google_credentials = GoogleCredentialsStore(
            sessionmaker=app.state.sessionmaker,
            cipher=app.state.cipher,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            clock=app.state.clock,
        )
        app.state.email_gateway = email_gateway or GmailApiGateway(
            credentials=app.state.google_credentials
        )
        # checkpointer + grafo: se crean una sola vez. Si la DB no responde al arrancar, la app
        # sigue levantando (`/health/ready` responde 503) y el chat falla hasta reiniciar.
        checkpointer = pool = store = None
        try:
            checkpointer, pool = await create_checkpointer(settings.database_url)
            store = await create_store(pool)
        except Exception:
            logger.exception("checkpointer no disponible: el chat no funcionará")
            if pool is not None:
                await pool.close()
            checkpointer = pool = store = None
        app.state.artifacts = StoreMessageArtifacts(store)
        app.state.mailbox_gateway = mailbox_gateway or GmailMcpGateway(
            credentials=app.state.google_credentials,
            url=settings.gmail_mcp_url,
            list_tool=settings.gmail_mcp_list_tool,
            send_tool=settings.gmail_mcp_send_tool,
            protocol_version=settings.gmail_mcp_protocol_version,
        )
        graph = build_graph(
            AgentDeps(
                llm=llm or OpenAiLlmProvider(settings),
                sessionmaker=app.state.sessionmaker,
                embedder=app.state.embedder,
                clock=app.state.clock,
                settings=settings,
                moderator=moderator
                or OpenAiModerator(
                    api_key=settings.openai_api_key,
                    model=settings.openai_moderation_model,
                    timeout_s=settings.openai_timeout_s,
                ),
                mailbox=app.state.mailbox_gateway,
                credentials=app.state.google_credentials,
                artifacts=app.state.artifacts,
                storage=app.state.storage,
                email_guard=app.state.email_guard,
            ),
            checkpointer,
        )
        app.state.agent = LangGraphAgentRunner(
            graph,
            clock=app.state.clock,
            recursion_limit=settings.agent_recursion_limit,
            prompt_versions=PROMPT_VERSIONS,
        )
        yield
        if pool is not None:
            await pool.close()
        await engine.dispose()

    app = FastAPI(title="Auto-Applier API", lifespan=lifespan)
    app.state.settings = settings
    app.state.clock = clock or SystemClock()
    app.state.tokens = JwtTokenService(
        secret=settings.jwt_secret,
        access_ttl_min=settings.jwt_access_ttl_min,
        clock=app.state.clock,
    )
    app.state.cipher = FernetCipher(settings.fernet_key)
    app.state.google = google or GoogleOAuthProvider(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
    )
    app.state.email_guard = OutgoingEmailGuard()
    app.state.rate_limiter = RateLimiter(app.state.clock)
    app.state.storage = LocalFileStorage(settings.storage_dir)
    app.state.parser = DefaultDocumentParser()
    app.state.chunker = TiktokenChunker()
    app.state.embedder = embedder or OpenAIEmbedder(
        api_key=settings.openai_api_key,
        model=settings.openai_embedding_model,
        dimensions=settings.embedding_dim,
        timeout_s=settings.openai_timeout_s,
        max_retries=settings.openai_max_retries,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)  # cubre también los errores
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.cookie_secure)  # más externo
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(admin.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    app.include_router(applications.router, prefix=API_PREFIX)
    app.include_router(interviews.router, prefix=API_PREFIX)
    app.include_router(dashboard.router, prefix=API_PREFIX)
    app.include_router(knowledge.router, prefix=API_PREFIX)
    app.include_router(chat.router, prefix=API_PREFIX)
    app.include_router(email.router, prefix=API_PREFIX)
    return app


app = create_app()
