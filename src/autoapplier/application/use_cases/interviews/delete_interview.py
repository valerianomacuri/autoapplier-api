from uuid import UUID

from autoapplier.application.ports.auth import UnitOfWork
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.interview_repository import InterviewRepository


class DeleteInterview:
    def __init__(self, *, interviews: InterviewRepository, uow: UnitOfWork):
        self._interviews = interviews
        self._uow = uow

    async def execute(self, user_id: UUID, interview_id: UUID) -> None:
        if not await self._interviews.delete(user_id, interview_id):
            raise NotFound("Entrevista no encontrada", code="INTERVIEW_NOT_FOUND")
        await self._uow.commit()
