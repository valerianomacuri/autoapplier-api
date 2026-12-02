from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from ..entities.interview import Interview
from ..value_objects.interview_type import InterviewType


class DashboardRepository(Protocol):
    """Consultas agregadas del dashboard. Todas filtran por `user_id`."""

    async def applications_total(self, user_id: UUID) -> int: ...

    async def applications_by_day(
        self, user_id: UUID, date_from: date, date_to: date
    ) -> dict[date, int]:
        """Σ count por día, ambos extremos inclusive. Solo días con registro."""
        ...

    async def interviews_total(self, user_id: UUID) -> int: ...

    async def count_interviews(
        self, user_id: UUID, *, start: datetime | None, end: datetime | None
    ) -> int:
        """Entrevistas con `start <= scheduled_at < end` (extremos opcionales)."""
        ...

    async def interviews_by_type(self, user_id: UUID) -> dict[InterviewType, int]:
        """Solo tipos con al menos una entrevista."""
        ...

    async def next_interview(self, user_id: UUID, now: datetime) -> Interview | None:
        """La entrevista con `scheduled_at > now` más cercana."""
        ...

    async def interviews_by_local_day(
        self, user_id: UUID, tz: str, *, start: datetime, end: datetime
    ) -> dict[date, int]:
        """Entrevistas con `start <= scheduled_at < end`, agrupadas por día local en `tz`."""
        ...
