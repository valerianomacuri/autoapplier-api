from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.application_day import ApplicationDay
from autoapplier.infrastructure.db.models.application_day import ApplicationDayModel


def _to_entity(m: ApplicationDayModel) -> ApplicationDay:
    return ApplicationDay(
        id=m.id, user_id=m.user_id, day=m.day, count=m.count, updated_at=m.updated_at
    )


class SqlApplicationDayRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def list_days(
        self, user_id: UUID, date_from: date | None, date_to: date | None
    ) -> list[ApplicationDay]:
        stmt = select(ApplicationDayModel).where(ApplicationDayModel.user_id == user_id)
        if date_from is not None:
            stmt = stmt.where(ApplicationDayModel.day >= date_from)
        if date_to is not None:
            stmt = stmt.where(ApplicationDayModel.day <= date_to)
        rows = (await self._s.execute(stmt.order_by(ApplicationDayModel.day.desc()))).scalars()
        return [_to_entity(m) for m in rows]

    async def _upsert(
        self, user_id: UUID, day: date, count: int, now: datetime, *, accumulate: bool
    ) -> ApplicationDay:
        stmt = pg_insert(ApplicationDayModel).values(
            id=uuid4(), user_id=user_id, day=day, count=count, updated_at=now
        )
        new_count = (
            ApplicationDayModel.count + stmt.excluded.count if accumulate else stmt.excluded.count
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_application_days_user_day",
            set_={"count": new_count, "updated_at": stmt.excluded.updated_at},
        ).returning(ApplicationDayModel)
        m = (await self._s.execute(stmt)).scalar_one()
        return _to_entity(m)

    async def add_amount(
        self, user_id: UUID, day: date, amount: int, now: datetime
    ) -> ApplicationDay:
        return await self._upsert(user_id, day, amount, now, accumulate=True)

    async def set_count(
        self, user_id: UUID, day: date, count: int, now: datetime
    ) -> ApplicationDay:
        return await self._upsert(user_id, day, count, now, accumulate=False)

    async def delete(self, user_id: UUID, day: date) -> bool:
        result = await self._s.execute(
            delete(ApplicationDayModel).where(
                ApplicationDayModel.user_id == user_id, ApplicationDayModel.day == day
            )
        )
        return result.rowcount > 0
