from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from autoapplier.infrastructure.config.settings import Settings, get_settings
from autoapplier.infrastructure.db.engine import create_engine
from autoapplier.infrastructure.db.session import create_sessionmaker
from autoapplier.infrastructure.http.error_handlers import register_error_handlers
from autoapplier.infrastructure.http.routers import health
from autoapplier.infrastructure.observability.logging import configure_logging
from autoapplier.infrastructure.observability.request_id import RequestIdMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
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
    return app


app = create_app()
