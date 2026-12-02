from datetime import date
from uuid import UUID

from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.use_cases.applications._rules import MAX_COUNT
from autoapplier.domain.entities.application_day import ApplicationDay
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.repositories.application_day_repository import ApplicationDayRepository


class SetDayCount:
    """Fija el valor del día (0..1000); crea el día si no existe."""

    def __init__(self, *, days: ApplicationDayRepository, clock: Clock, uow: UnitOfWork):
        self._days = days
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, day: date, count: int) -> ApplicationDay:
        if not 0 <= count <= MAX_COUNT:
            raise ValidationError(f"count debe estar entre 0 y {MAX_COUNT}")
        result = await self._days.set_count(user_id, day, count, self._clock.now())
        await self._uow.commit()
        return result
