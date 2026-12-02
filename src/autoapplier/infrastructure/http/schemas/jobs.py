from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from autoapplier.domain.entities.job_posting import JobPosting
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary, SalaryPeriod
from autoapplier.infrastructure.http.schemas.auth import CamelModel


class SalaryModel(CamelModel):
    min: Decimal | None = None
    max: Decimal | None = None
    currency: str | None = None
    period: Literal["year", "month", "hour"] | None = None
    raw: str | None = None

    def to_domain(self) -> Salary:
        return Salary(
            min=self.min,
            max=self.max,
            currency=self.currency,
            period=SalaryPeriod(self.period) if self.period else None,
            raw=self.raw,
        )

    @classmethod
    def from_domain(cls, s: Salary) -> "SalaryModel":
        return cls(
            min=s.min,
            max=s.max,
            currency=s.currency,
            period=s.period.value if s.period else None,
            raw=s.raw,
        )


class JobOut(CamelModel):
    id: UUID
    company: str
    position: str
    technologies: list[str]
    modality: Literal["remote", "hybrid", "onsite", "unknown"]
    location: str | None
    seniority: str | None
    salary: SalaryModel | None
    contact_email: str | None
    url: str | None
    raw_description: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, j: JobPosting) -> "JobOut":
        return cls(
            id=j.id,
            company=j.company,
            position=j.position,
            technologies=j.technologies,
            modality=j.modality.value,
            location=j.location,
            seniority=j.seniority,
            salary=SalaryModel.from_domain(j.salary) if j.salary else None,
            contact_email=j.contact_email,
            url=j.url,
            raw_description=j.raw_description,
            created_at=j.created_at,
            updated_at=j.updated_at,
        )


class JobPage(CamelModel):
    items: list[JobOut]
    total: int


class JobPatch(CamelModel):
    company: str | None = None
    position: str | None = None
    technologies: list[str] | None = None
    modality: Literal["remote", "hybrid", "onsite", "unknown"] | None = None
    location: str | None = None
    seniority: str | None = None
    salary: SalaryModel | None = None
    contact_email: str | None = None
    url: str | None = None
    raw_description: str | None = None

    #: campos que no admiten null (requeridos en la entidad)
    _NOT_NULLABLE = frozenset(
        {"company", "position", "technologies", "modality", "raw_description"}
    )

    def to_changes(self) -> dict[str, Any]:
        """Solo los campos enviados, ya como tipos de dominio. null en un requerido → se ignora."""
        changes: dict[str, Any] = {}
        for name in self.model_fields_set:
            value = getattr(self, name)
            if value is None and name in self._NOT_NULLABLE:
                continue
            if name == "modality":
                value = Modality(value)
            elif name == "salary" and value is not None:
                value = value.to_domain()
            changes[name] = value
        return changes
