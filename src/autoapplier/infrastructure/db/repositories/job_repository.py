from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary, SalaryPeriod
from autoapplier.infrastructure.db.models.job_posting import JobPostingModel


def _to_entity(m: JobPostingModel) -> JobPosting:
    has_salary = any(
        v is not None
        for v in (m.salary_min, m.salary_max, m.salary_currency, m.salary_period, m.salary_raw)
    )
    salary = (
        Salary(
            min=m.salary_min,
            max=m.salary_max,
            currency=m.salary_currency,
            period=SalaryPeriod(m.salary_period) if m.salary_period else None,
            raw=m.salary_raw,
        )
        if has_salary
        else None
    )
    return JobPosting(
        id=m.id,
        user_id=m.user_id,
        company=m.company,
        position=m.position,
        technologies=list(m.technologies),
        modality=Modality(m.modality),
        location=m.location,
        seniority=m.seniority,
        salary=salary,
        contact_email=m.contact_email,
        url=m.url,
        raw_description=m.raw_description,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _values(job: JobPosting) -> dict[str, Any]:
    s = job.salary
    return {
        "company": job.company,
        "position": job.position,
        "technologies": job.technologies,
        "modality": job.modality.value,
        "location": job.location,
        "seniority": job.seniority,
        "salary_min": s.min if s else None,
        "salary_max": s.max if s else None,
        "salary_currency": s.currency if s else None,
        "salary_period": s.period.value if s and s.period else None,
        "salary_raw": s.raw if s else None,
        "contact_email": job.contact_email,
        "url": job.url,
        "raw_description": job.raw_description,
        "updated_at": job.updated_at,
    }


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqlJobPostingRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, job: JobPosting) -> None:
        self._s.add(
            JobPostingModel(
                id=job.id, user_id=job.user_id, created_at=job.created_at, **_values(job)
            )
        )
        await self._s.flush()

    async def get(self, user_id: UUID, job_id: UUID) -> JobPosting | None:
        m = (
            await self._s.execute(
                select(JobPostingModel).where(
                    JobPostingModel.id == job_id, JobPostingModel.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def update(self, job: JobPosting) -> None:
        await self._s.execute(
            update(JobPostingModel)
            .where(JobPostingModel.id == job.id, JobPostingModel.user_id == job.user_id)
            .values(**_values(job))
        )

    async def delete(self, user_id: UUID, job_id: UUID) -> bool:
        result = await self._s.execute(
            delete(JobPostingModel).where(
                JobPostingModel.id == job_id, JobPostingModel.user_id == user_id
            )
        )
        return result.rowcount > 0

    async def list_paginated(
        self,
        user_id: UUID,
        *,
        q: str | None,
        modality: Modality | None,
        newest_first: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[JobPosting], int]:
        conditions = [JobPostingModel.user_id == user_id]
        if modality is not None:
            conditions.append(JobPostingModel.modality == modality.value)
        if q:
            pattern = f"%{_escape_like(q)}%"
            conditions.append(
                or_(
                    JobPostingModel.company.ilike(pattern, escape="\\"),
                    JobPostingModel.position.ilike(pattern, escape="\\"),
                    func.array_to_string(JobPostingModel.technologies, " ").ilike(
                        pattern, escape="\\"
                    ),
                )
            )
        total = (
            await self._s.execute(
                select(func.count()).select_from(JobPostingModel).where(*conditions)
            )
        ).scalar_one()
        order = JobPostingModel.created_at.desc() if newest_first else JobPostingModel.created_at
        rows = (
            (
                await self._s.execute(
                    select(JobPostingModel)
                    .where(*conditions)
                    .order_by(order, JobPostingModel.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return [_to_entity(m) for m in rows], total

    async def find_duplicate(
        self, user_id: UUID, *, company: str, position: str, url: str | None
    ) -> JobPosting | None:
        match = (func.lower(func.trim(JobPostingModel.company)) == company.strip().lower()) & (
            func.lower(func.trim(JobPostingModel.position)) == position.strip().lower()
        )
        if url and url.strip():
            match = match | (JobPostingModel.url == url.strip())
        m = (
            (
                await self._s.execute(
                    select(JobPostingModel)
                    .where(JobPostingModel.user_id == user_id, match)
                    .order_by(JobPostingModel.created_at)
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        return _to_entity(m) if m else None

    async def list_companies(self, user_id: UUID) -> list[str]:
        rows = await self._s.execute(
            select(JobPostingModel.company)
            .where(JobPostingModel.user_id == user_id)
            .distinct()
            .order_by(JobPostingModel.company)
        )
        return list(rows.scalars().all())
