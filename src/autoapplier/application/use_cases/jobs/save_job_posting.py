from uuid import UUID, uuid4

from autoapplier.application.dto.jobs import JobPostingInput
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository


class SaveJobPosting:
    """Guarda una JD. No tiene endpoint: lo usará el agente tras la confirmación HITL (B5)."""

    def __init__(self, *, jobs: JobPostingRepository, clock: Clock, uow: UnitOfWork):
        self._jobs = jobs
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, data: JobPostingInput) -> JobPosting:
        now = self._clock.now()
        job = JobPosting(
            id=uuid4(),
            user_id=user_id,
            company=data.company,
            position=data.position,
            technologies=list(data.technologies),
            modality=data.modality,
            location=data.location,
            seniority=data.seniority,
            salary=data.salary,
            contact_email=data.contact_email,
            url=data.url,
            raw_description=data.raw_description,
            created_at=now,
            updated_at=now,
        )
        await self._jobs.add(job)
        await self._uow.commit()
        return job
