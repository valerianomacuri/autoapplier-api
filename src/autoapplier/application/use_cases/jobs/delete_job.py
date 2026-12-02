from uuid import UUID

from autoapplier.application.ports.auth import UnitOfWork
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository


class DeleteJob:
    def __init__(self, *, jobs: JobPostingRepository, uow: UnitOfWork):
        self._jobs = jobs
        self._uow = uow

    async def execute(self, user_id: UUID, job_id: UUID) -> None:
        if not await self._jobs.delete(user_id, job_id):
            raise NotFound("Posición no encontrada", code="JOB_NOT_FOUND")
        await self._uow.commit()
