from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from autoapplier.application.dto.dashboard import DashboardSummary, SeriesPoint
from autoapplier.infrastructure.http.schemas.auth import CamelModel
from autoapplier.infrastructure.http.schemas.interviews import InterviewTypeLiteral

Metric = Literal["applications", "interviews"]
Granularity = Literal["day", "week", "month"]


class ApplicationsSummaryOut(CamelModel):
    total: int
    today: int
    last_7d: int = Field(alias="last7d")
    last_30d: int = Field(alias="last30d")
    last_90d: int = Field(alias="last90d")
    this_week: int
    this_month: int
    avg_per_day_7d: float = Field(alias="avgPerDay7d")
    avg_per_day_30d: float = Field(alias="avgPerDay30d")


class NextInterviewOut(CamelModel):
    id: UUID
    company_name: str
    type: InterviewTypeLiteral
    scheduled_at: datetime


class InterviewsSummaryOut(CamelModel):
    total: int
    this_week: int
    last_7d: int = Field(alias="last7d")
    last_30d: int = Field(alias="last30d")
    upcoming_count: int
    next: NextInterviewOut | None
    by_type: dict[str, int]


class DashboardSummaryOut(CamelModel):
    applications: ApplicationsSummaryOut
    interviews: InterviewsSummaryOut

    @classmethod
    def from_domain(cls, s: DashboardSummary) -> "DashboardSummaryOut":
        a, i = s.applications, s.interviews
        return cls(
            applications=ApplicationsSummaryOut(
                total=a.total,
                today=a.today,
                last_7d=a.last_7d,
                last_30d=a.last_30d,
                last_90d=a.last_90d,
                this_week=a.this_week,
                this_month=a.this_month,
                avg_per_day_7d=a.avg_per_day_7d,
                avg_per_day_30d=a.avg_per_day_30d,
            ),
            interviews=InterviewsSummaryOut(
                total=i.total,
                this_week=i.this_week,
                last_7d=i.last_7d,
                last_30d=i.last_30d,
                upcoming_count=i.upcoming_count,
                next=(
                    NextInterviewOut(
                        id=i.next.id,
                        company_name=i.next.company_name,
                        type=i.next.type.value,
                        scheduled_at=i.next.scheduled_at,
                    )
                    if i.next
                    else None
                ),
                by_type={t.value: n for t, n in i.by_type.items()},
            ),
        )


class SeriesPointOut(CamelModel):
    bucket: date
    value: int

    @classmethod
    def from_domain(cls, p: SeriesPoint) -> "SeriesPointOut":
        return cls(bucket=p.bucket, value=p.value)
