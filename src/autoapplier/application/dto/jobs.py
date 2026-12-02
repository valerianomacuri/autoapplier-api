from dataclasses import dataclass
from uuid import UUID

from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary


@dataclass(frozen=True, slots=True)
class JobPostingInput:
    """Datos de una JD sin id/user_id/fechas (equivale a JobPostingInput del contrato)."""

    company: str
    position: str
    raw_description: str
    technologies: list[str]
    modality: Modality = Modality.UNKNOWN
    location: str | None = None
    seniority: str | None = None
    salary: Salary | None = None
    contact_email: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class JobPage:
    items: list[JobPosting]
    total: int


@dataclass(frozen=True, slots=True)
class JobListQuery:
    user_id: UUID
    q: str | None = None
    modality: Modality | None = None
    newest_first: bool = True
    limit: int = 50
    offset: int = 0
