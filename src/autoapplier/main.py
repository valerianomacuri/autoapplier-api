from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from autoapplier.application.ports.auth import Clock, GoogleIdentityProvider
from autoapplier.infrastructure.auth.clock import SystemClock
from autoapplier.infrastructure.auth.fernet_cipher import FernetCipher
from autoapplier.infrastructure.auth.google_oauth import GoogleOAuthProvider
from autoapplier.infrastructure.auth.jwt_service import JwtTokenService
from autoapplier.infrastructure.config.settings import Settings, get_settings
from autoapplier.infrastructure.db.engine import create_engine
from autoapplier.infrastructure.db.session import create_sessionmaker
from autoapplier.infrastructure.http.error_handlers import register_error_handlers
from autoapplier.infrastructure.http.routers import (
    admin,
    applications,
    auth,
    dashboard,
    health,
    interviews,
    jobs,
)
from autoapplier.infrastructure.observability.logging import configure_logging
from autoapplier.infrastructure.observability.request_id import RequestIdMiddleware

API_PREFIX = "/api/v1"


def create_app(
    settings: Settings | None = None,
    *,
    google: GoogleIdentityProvider | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.database_url)
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        yield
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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)  # más externo: cubre también los errores
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(admin.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    app.include_router(applications.router, prefix=API_PREFIX)
    app.include_router(interviews.router, prefix=API_PREFIX)
    app.include_router(dashboard.router, prefix=API_PREFIX)
    return app


app = create_app()
