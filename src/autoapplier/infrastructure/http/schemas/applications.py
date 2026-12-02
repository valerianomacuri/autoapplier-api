from datetime import date, datetime

from pydantic import Field

from autoapplier.domain.entities.application_day import ApplicationDay
from autoapplier.infrastructure.http.schemas.auth import CamelModel


class ApplicationDayOut(CamelModel):
    day: date
    count: int
    updated_at: datetime

    @classmethod
    def from_domain(cls, d: ApplicationDay) -> "ApplicationDayOut":
        return cls(day=d.day, count=d.count, updated_at=d.updated_at)


class AddApplicationsBody(CamelModel):
    day: date
    amount: int = Field(ge=1, le=100)


class SetDayCountBody(CamelModel):
    count: int = Field(ge=0, le=1000)
