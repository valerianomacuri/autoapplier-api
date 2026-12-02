from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from autoapplier.domain.value_objects.interview_type import InterviewType


@dataclass(frozen=True, slots=True)
class ApplicationsSummary:
    total: int
    today: int
    last_7d: int
    last_30d: int
    last_90d: int
    this_week: int
    this_month: int
    avg_per_day_7d: float
    avg_per_day_30d: float


@dataclass(frozen=True, slots=True)
class NextInterview:
    id: UUID
    company_name: str
    type: InterviewType
    scheduled_at: datetime


@dataclass(frozen=True, slots=True)
class InterviewsSummary:
    total: int
    this_week: int
    last_7d: int
    last_30d: int
    upcoming_count: int
    next: NextInterview | None
    by_type: dict[InterviewType, int]


@dataclass(frozen=True, slots=True)
class DashboardSummary:
    applications: ApplicationsSummary
    interviews: InterviewsSummary


@dataclass(frozen=True, slots=True)
class SeriesPoint:
    bucket: date
    value: int
