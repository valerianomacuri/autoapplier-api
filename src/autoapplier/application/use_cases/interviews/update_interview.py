from dataclasses import replace
from typing import Any
from uuid import UUID

from autoapplier.application.dto.interviews import InterviewView
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.use_cases.interviews._helpers import require_aware
from autoapplier.domain.errors import NotFound, ValidationError
from autoapplier.domain.repositories.interview_repository import InterviewRepository
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository

EDITABLE_FIELDS = frozenset({"company_name", "job_posting_id", "scheduled_at", "type", "job_url"})


class UpdateInterview:
    """PATCH parcial: changes contiene solo los campos enviados."""

    def __init__(
        self,
        *,
        interviews: InterviewRepository,
        jobs: JobPostingRepository,
        clock: Clock,
        uow: UnitOfWork,
    ):
        self._interviews = interviews
        self._jobs = jobs
        self._clock = clock
        self._uow = uow

    async def execute(
        self, user_id: UUID, interview_id: UUID, changes: dict[str, Any]
    ) -> InterviewView:
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise ValidationError(f"Campos no editables: {sorted(unknown)}")
        interview = await self._interviews.get(user_id, interview_id)
        if interview is None:
            raise NotFound("Entrevista no encontrada", code="INTERVIEW_NOT_FOUND")

        changes = dict(changes)
        if "scheduled_at" in changes:
            require_aware(changes["scheduled_at"])
        if "company_name" in changes:
            name = (changes["company_name"] or "").strip()
            if not name:
                raise ValidationError("companyName no puede estar vacío")
            changes["company_name"] = name
        job_id = changes.get("job_posting_id")
        if job_id is not None:
            job = await self._jobs.get(user_id, job_id)
            if job is None:
                raise NotFound("Posición no encontrada", code="JOB_NOT_FOUND")
            changes.setdefault("company_name", job.company)
            if job.url and not changes.get("job_url"):
                changes["job_url"] = job.url

        now = self._clock.now()
        updated = replace(interview, **changes, updated_at=now)
        await self._interviews.update(updated)
        await self._uow.commit()
        return InterviewView(updated, updated.status(now))
