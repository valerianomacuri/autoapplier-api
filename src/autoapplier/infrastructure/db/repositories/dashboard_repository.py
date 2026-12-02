from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.interview import Interview
from autoapplier.domain.value_objects.interview_type import InterviewType
from autoapplier.infrastructure.db.models.application_day import ApplicationDayModel
from autoapplier.infrastructure.db.models.interview import InterviewModel
from autoapplier.infrastructure.db.repositories.interview_repository import _to_entity


class SqlDashboardRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def applications_total(self, user_id: UUID) -> int:
        stmt = select(func.coalesce(func.sum(ApplicationDayModel.count), 0)).where(
            ApplicationDayModel.user_id == user_id
        )
        return int((await self._s.execute(stmt)).scalar_one())

    async def applications_by_day(
        self, user_id: UUID, date_from: date, date_to: date
    ) -> dict[date, int]:
        stmt = (
            select(ApplicationDayModel.day, func.sum(ApplicationDayModel.count))
            .where(
                ApplicationDayModel.user_id == user_id,
                ApplicationDayModel.day >= date_from,
                ApplicationDayModel.day <= date_to,
            )
            .group_by(ApplicationDayModel.day)
        )
        return {day: int(total) for day, total in (await self._s.execute(stmt)).all()}

    async def interviews_total(self, user_id: UUID) -> int:
        return await self.count_interviews(user_id, start=None, end=None)

    async def count_interviews(
        self, user_id: UUID, *, start: datetime | None, end: datetime | None
    ) -> int:
        stmt = (
            select(func.count())
            .select_from(InterviewModel)
            .where(InterviewModel.user_id == user_id)
        )
        if start is not None:
            stmt = stmt.where(InterviewModel.scheduled_at >= start)
        if end is not None:
            stmt = stmt.where(InterviewModel.scheduled_at < end)
        return int((await self._s.execute(stmt)).scalar_one())

    async def interviews_by_type(self, user_id: UUID) -> dict[InterviewType, int]:
        stmt = (
            select(InterviewModel.type, func.count())
            .where(InterviewModel.user_id == user_id)
            .group_by(InterviewModel.type)
        )
        return {InterviewType(t): int(n) for t, n in (await self._s.execute(stmt)).all()}

    async def next_interview(self, user_id: UUID, now: datetime) -> Interview | None:
        stmt = (
            select(InterviewModel)
            .where(InterviewModel.user_id == user_id, InterviewModel.scheduled_at > now)
            .order_by(InterviewModel.scheduled_at.asc())
            .limit(1)
        )
        m = (await self._s.execute(stmt)).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def interviews_by_local_day(
        self, user_id: UUID, tz: str, *, start: datetime, end: datetime
    ) -> dict[date, int]:
        local_day = func.date(func.timezone(tz, InterviewModel.scheduled_at))
        stmt = (
            select(local_day, func.count())
            .where(
                InterviewModel.user_id == user_id,
                InterviewModel.scheduled_at >= start,
                InterviewModel.scheduled_at < end,
            )
            .group_by(local_day)
        )
        return {day: int(n) for day, n in (await self._s.execute(stmt)).all()}
