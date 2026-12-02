from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ..value_objects.interview_type import InterviewType


@dataclass(slots=True)
class Interview:
    id: UUID
    user_id: UUID
    company_name: str
    job_posting_id: UUID | None
    scheduled_at: datetime
    type: InterviewType
    job_url: str | None
    created_at: datetime
    updated_at: datetime

    def status(self, now: datetime) -> str:
        """Estado derivado (no se guarda): `upcoming` si scheduled_at > now, si no `past`."""
        return "upcoming" if self.scheduled_at > now else "past"
