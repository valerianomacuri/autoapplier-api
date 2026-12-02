from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from ..entities.application_day import ApplicationDay


class ApplicationDayRepository(Protocol):
    async def list_days(
        self, user_id: UUID, date_from: date | None, date_to: date | None
    ) -> list[ApplicationDay]: ...

    async def add_amount(
        self, user_id: UUID, day: date, amount: int, now: datetime
    ) -> ApplicationDay:
        """Upsert atómico: count += amount."""
        ...

    async def set_count(
        self, user_id: UUID, day: date, count: int, now: datetime
    ) -> ApplicationDay:
        """Upsert: fija el valor."""
        ...

    async def delete(self, user_id: UUID, day: date) -> bool: ...
