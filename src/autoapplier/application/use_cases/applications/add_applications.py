from datetime import date
from uuid import UUID

from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.use_cases.applications._rules import MAX_ADD
from autoapplier.domain.entities.application_day import ApplicationDay
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.repositories.application_day_repository import ApplicationDayRepository


class AddApplications:
    """Upsert sumando: count += amount (1..100)."""

    def __init__(self, *, days: ApplicationDayRepository, clock: Clock, uow: UnitOfWork):
        self._days = days
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, day: date, amount: int) -> ApplicationDay:
        if not 1 <= amount <= MAX_ADD:
            raise ValidationError(f"amount debe estar entre 1 y {MAX_ADD}")
        result = await self._days.add_amount(user_id, day, amount, self._clock.now())
        await self._uow.commit()
        return result
