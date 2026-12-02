from uuid import UUID

from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository


class ListCompanies:
    def __init__(self, *, jobs: JobPostingRepository):
        self._jobs = jobs

    async def execute(self, user_id: UUID) -> list[str]:
        return await self._jobs.list_companies(user_id)
