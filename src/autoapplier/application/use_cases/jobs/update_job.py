from dataclasses import replace
from typing import Any
from uuid import UUID

from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.errors import NotFound, ValidationError
from autoapplier.domain.repositories.job_posting_repository import JobPostingRepository

EDITABLE_FIELDS = frozenset(
    {
        "company",
        "position",
        "technologies",
        "modality",
        "location",
        "seniority",
        "salary",
        "contact_email",
        "url",
        "raw_description",
    }
)


class UpdateJob:
    """PATCH parcial: `changes` contiene solo los campos enviados (valores ya tipados)."""

    def __init__(self, *, jobs: JobPostingRepository, clock: Clock, uow: UnitOfWork):
        self._jobs = jobs
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, job_id: UUID, changes: dict[str, Any]) -> JobPosting:
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise ValidationError(f"Campos no editables: {sorted(unknown)}")
        job = await self._jobs.get(user_id, job_id)
        if job is None:
            raise NotFound("Posición no encontrada", code="JOB_NOT_FOUND")
        # replace() reconstruye la entidad: se revalidan invariantes y normalización
        updated = replace(job, **changes, updated_at=self._clock.now())
        await self._jobs.update(updated)
        await self._uow.commit()
        return updated
