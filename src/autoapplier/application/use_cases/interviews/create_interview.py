from datetime import datetime
from uuid import UUID, uuid4

from autoapplier.application.dto.interviews import InterviewView
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.use_cases.interviews._helpers import require_aware
from autoapplier.domain.entities.interview import Interview
from autoapplier.domain.errors import NotFound, ValidationError
from autoapplier.domain.repositories.interview_repository import InterviewRepository
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository
from autoapplier.domain.value_objects.interview_type import InterviewType


class CreateInterview:
    """Con job_posting_id: copia url de la JD si falta job_url y company si falta el nombre."""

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
        self,
        user_id: UUID,
        *,
        company_name: str | None,
        job_posting_id: UUID | None,
        scheduled_at: datetime,
        type: InterviewType,
        job_url: str | None,
    ) -> InterviewView:
        require_aware(scheduled_at)
        company = (company_name or "").strip() or None
        if job_posting_id is not None:
            job = await self._jobs.get(user_id, job_posting_id)
            if job is None:
                raise NotFound("Posición no encontrada", code="JOB_NOT_FOUND")
            company = company or job.company
            job_url = job_url or job.url
        if company is None:
            raise ValidationError("companyName es requerido si no se indica jobPostingId")
        now = self._clock.now()
        interview = Interview(
            id=uuid4(),
            user_id=user_id,
            company_name=company,
            job_posting_id=job_posting_id,
            scheduled_at=scheduled_at,
            type=type,
            job_url=job_url,
            created_at=now,
            updated_at=now,
        )
        await self._interviews.add(interview)
        await self._uow.commit()
        return InterviewView(interview, interview.status(now))
