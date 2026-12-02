from autoapplier.application.dto.jobs import JobListQuery, JobPage
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository


class ListJobs:
    def __init__(self, *, jobs: JobPostingRepository):
        self._jobs = jobs

    async def execute(self, query: JobListQuery) -> JobPage:
        items, total = await self._jobs.list_paginated(
            query.user_id,
            q=query.q.strip() if query.q and query.q.strip() else None,
            modality=query.modality,
            newest_first=query.newest_first,
            limit=query.limit,
            offset=query.offset,
        )
        return JobPage(items=items, total=total)
