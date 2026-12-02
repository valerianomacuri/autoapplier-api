from typing import Protocol
from uuid import UUID

from ..entities.job_posting import JobPosting
from ..value_objects.modality import Modality


class JobPostingRepository(Protocol):
    async def add(self, job: JobPosting) -> None: ...

    async def get(self, user_id: UUID, job_id: UUID) -> JobPosting | None: ...

    async def update(self, job: JobPosting) -> None: ...

    async def delete(self, user_id: UUID, job_id: UUID) -> bool: ...

    async def list_paginated(
        self,
        user_id: UUID,
        *,
        q: str | None,
        modality: Modality | None,
        newest_first: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[JobPosting], int]: ...

    async def list_companies(self, user_id: UUID) -> list[str]: ...

    async def find_duplicate(
        self, user_id: UUID, *, company: str, position: str, url: str | None
    ) -> JobPosting | None:
        """Misma `url`, o misma `company`+`position` (sin distinguir mayúsculas ni espacios)."""
        ...
