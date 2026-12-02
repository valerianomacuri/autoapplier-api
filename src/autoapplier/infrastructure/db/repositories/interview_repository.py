from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.interview import Interview
from autoapplier.domain.value_objects.interview_type import InterviewType
from autoapplier.infrastructure.db.models.interview import InterviewModel


def _to_entity(m: InterviewModel) -> Interview:
    return Interview(
        id=m.id,
        user_id=m.user_id,
        company_name=m.company_name,
        job_posting_id=m.job_posting_id,
        scheduled_at=m.scheduled_at,
        type=InterviewType(m.type),
        job_url=m.job_url,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


class SqlInterviewRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, interview: Interview) -> None:
        self._s.add(
            InterviewModel(
                id=interview.id,
                user_id=interview.user_id,
                company_name=interview.company_name,
                job_posting_id=interview.job_posting_id,
                scheduled_at=interview.scheduled_at,
                type=interview.type.value,
                job_url=interview.job_url,
                created_at=interview.created_at,
                updated_at=interview.updated_at,
            )
        )
        await self._s.flush()

    async def get(self, user_id: UUID, interview_id: UUID) -> Interview | None:
        m = (
            await self._s.execute(
                select(InterviewModel).where(
                    InterviewModel.id == interview_id, InterviewModel.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def update(self, interview: Interview) -> None:
        await self._s.execute(
            update(InterviewModel)
            .where(InterviewModel.id == interview.id, InterviewModel.user_id == interview.user_id)
            .values(
                company_name=interview.company_name,
                job_posting_id=interview.job_posting_id,
                scheduled_at=interview.scheduled_at,
                type=interview.type.value,
                job_url=interview.job_url,
                updated_at=interview.updated_at,
            )
        )

    async def delete(self, user_id: UUID, interview_id: UUID) -> bool:
        result = await self._s.execute(
            delete(InterviewModel).where(
                InterviewModel.id == interview_id, InterviewModel.user_id == user_id
            )
        )
        return result.rowcount > 0

    async def list(
        self,
        user_id: UUID,
        *,
        status: str,
        now: datetime,
        type: InterviewType | None,
    ) -> list[Interview]:
        stmt = select(InterviewModel).where(InterviewModel.user_id == user_id)
        if type is not None:
            stmt = stmt.where(InterviewModel.type == type.value)
        if status == "upcoming":
            stmt = stmt.where(InterviewModel.scheduled_at > now).order_by(
                InterviewModel.scheduled_at.asc()
            )
        elif status == "past":
            stmt = stmt.where(InterviewModel.scheduled_at <= now).order_by(
                InterviewModel.scheduled_at.desc()
            )
        else:
            stmt = stmt.order_by(InterviewModel.scheduled_at.desc())
        rows = (await self._s.execute(stmt)).scalars()
        return [_to_entity(m) for m in rows]
