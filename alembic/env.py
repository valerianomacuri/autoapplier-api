import asyncio
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from autoapplier.infrastructure.config.settings import get_settings
from autoapplier.infrastructure.db import models  # noqa: F401  (registra tablas en Base.metadata)
from autoapplier.infrastructure.db.models.base import Base

config = context.config
config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Importa aquí los módulos de infrastructure/db/models/* para que `autogenerate` los vea.
target_metadata = Base.metadata

# Tablas que crea y versiona LangGraph (`AsyncPostgresSaver/AsyncPostgresStore.setup()`):
# no están en nuestros modelos y Alembic no debe tocarlas ni proponer borrarlas.
LANGGRAPH_TABLES = frozenset(
    {
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
        "store",
        "store_migrations",
    }
)


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "table" and reflected and name in LANGGRAPH_TABLES:
        return False
    # sus índices (p. ej. `checkpoints_thread_id_idx`) cuelgan de esas tablas
    table = getattr(obj, "table", None)
    return not (type_ == "index" and table is not None and table.name in LANGGRAPH_TABLES)


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    # psycopg async no funciona con ProactorEventLoop (Windows).
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(run_async_migrations(), loop_factory=loop_factory)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
