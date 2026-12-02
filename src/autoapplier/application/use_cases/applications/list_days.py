from datetime import date
from uuid import UUID

from autoapplier.domain.entities.application_day import ApplicationDay
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.repositories.application_day_repository import ApplicationDayRepository


class ListDays:
    def __init__(self, *, days: ApplicationDayRepository):
        self._days = days

    async def execute(
        self, user_id: UUID, date_from: date | None, date_to: date | None
    ) -> list[ApplicationDay]:
        if date_from and date_to and date_from > date_to:
            raise ValidationError("from no puede ser posterior a to")
        return await self._days.list_days(user_id, date_from, date_to)
