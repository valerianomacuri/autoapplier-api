from datetime import date
from uuid import UUID

from autoapplier.application.ports.auth import UnitOfWork
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.application_day_repository import ApplicationDayRepository


class DeleteDay:
    def __init__(self, *, days: ApplicationDayRepository, uow: UnitOfWork):
        self._days = days
        self._uow = uow

    async def execute(self, user_id: UUID, day: date) -> None:
        if not await self._days.delete(user_id, day):
            raise NotFound("Día no encontrado", code="DAY_NOT_FOUND")
        await self._uow.commit()
