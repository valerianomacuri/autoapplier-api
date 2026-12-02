from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from autoapplier.application.dto.interviews import InterviewView
from autoapplier.domain.value_objects.interview_type import InterviewType
from autoapplier.infrastructure.http.schemas.auth import CamelModel

InterviewTypeLiteral = Literal[
    "hr",
    "technical_theory",
    "live_coding",
    "take_home_defense",
    "system_design",
    "algorithms",
    "cultural",
]


class InterviewOut(CamelModel):
    id: UUID
    company_name: str
    job_posting_id: UUID | None
    scheduled_at: datetime
    type: InterviewTypeLiteral
    job_url: str | None
    status: Literal["upcoming", "past"]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_view(cls, v: InterviewView) -> "InterviewOut":
        i = v.interview
        return cls(
            id=i.id,
            company_name=i.company_name,
            job_posting_id=i.job_posting_id,
            scheduled_at=i.scheduled_at,
            type=i.type.value,
            job_url=i.job_url,
            status=v.status,  # type: ignore[arg-type]
            created_at=i.created_at,
            updated_at=i.updated_at,
        )


class InterviewCreate(CamelModel):
    company_name: str | None = None
    job_posting_id: UUID | None = None
    scheduled_at: datetime
    type: InterviewTypeLiteral
    job_url: str | None = None


class InterviewPatch(CamelModel):
    company_name: str | None = None
    job_posting_id: UUID | None = None
    scheduled_at: datetime | None = None
    type: InterviewTypeLiteral | None = None
    job_url: str | None = None

    def to_changes(self) -> dict[str, Any]:
        """Solo los campos enviados, como tipos de dominio. null en requeridos se ignora."""
        changes: dict[str, Any] = {}
        for name in self.model_fields_set:
            value = getattr(self, name)
            if value is None and name in {"company_name", "scheduled_at", "type"}:
                continue
            if name == "type":
                value = InterviewType(value)
            changes[name] = value
        return changes
