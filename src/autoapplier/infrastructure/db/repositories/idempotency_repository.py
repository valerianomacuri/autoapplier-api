from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.infrastructure.db.models.idempotency import IdempotencyKeyModel as Model


class SqlIdempotencyRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def purge_older_than(self, cutoff: datetime) -> None:
        await self._s.execute(delete(Model).where(Model.created_at < cutoff))

    async def reserve(self, user_id: UUID, key: str, now: datetime) -> bool:
        stmt = (
            pg_insert(Model)
            .values(user_id=user_id, key=key, response_json=None, created_at=now)
            .on_conflict_do_nothing(index_elements=[Model.user_id, Model.key])
            .returning(Model.key)
        )
        return (await self._s.execute(stmt)).scalar_one_or_none() is not None

    async def get_response(self, user_id: UUID, key: str) -> dict[str, Any] | None:
        return (
            await self._s.execute(
                select(Model.response_json).where(Model.user_id == user_id, Model.key == key)
            )
        ).scalar_one_or_none()

    async def complete(self, user_id: UUID, key: str, response: dict[str, Any]) -> None:
        await self._s.execute(
            update(Model)
            .where(Model.user_id == user_id, Model.key == key)
            .values(response_json=response)
        )

    async def release(self, user_id: UUID, key: str) -> None:
        await self._s.execute(delete(Model).where(Model.user_id == user_id, Model.key == key))
