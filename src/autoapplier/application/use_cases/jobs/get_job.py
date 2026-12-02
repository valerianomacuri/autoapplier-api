from uuid import UUID

from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository


class GetJob:
    def __init__(self, *, jobs: JobPostingRepository):
        self._jobs = jobs

    async def execute(self, user_id: UUID, job_id: UUID) -> JobPosting:
        job = await self._jobs.get(user_id, job_id)
        if job is None:
            raise NotFound("Posición no encontrada", code="JOB_NOT_FOUND")
        return job
