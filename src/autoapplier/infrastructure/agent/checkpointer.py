from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


async def create_checkpointer(
    database_url: str, *, connect_timeout: float = 5.0
) -> tuple[AsyncPostgresSaver, AsyncConnectionPool]:
    """Pool psycopg propio (URL sin `+psycopg`) y `setup()` idempotente de las tablas.

    Lanza `PoolTimeout` si la DB no responde en `connect_timeout` segundos (el pool se cierra).
    """
    conninfo = database_url.replace("+psycopg", "", 1)
    pool = AsyncConnectionPool(
        conninfo,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=False,
    )
    try:
        await pool.open(wait=True, timeout=connect_timeout)
        saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
        await saver.setup()
    except BaseException:
        await pool.close()
        raise
    return saver, pool


async def create_store(pool: AsyncConnectionPool) -> AsyncPostgresStore:
    """LangGraph Store sobre el mismo pool: `setup()` idempotente (tablas `store*`)."""
    store = AsyncPostgresStore(pool)  # type: ignore[arg-type]
    await store.setup()
    return store
