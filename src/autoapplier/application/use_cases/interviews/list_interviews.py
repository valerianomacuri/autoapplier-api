from uuid import UUID

from autoapplier.application.dto.interviews import InterviewView
from autoapplier.application.ports.auth import Clock
from autoapplier.domain.repositories.interview_repository import InterviewRepository
from autoapplier.domain.value_objects.interview_type import InterviewType


class ListInterviews:
    def __init__(self, *, interviews: InterviewRepository, clock: Clock):
        self._interviews = interviews
        self._clock = clock

    async def execute(
        self, user_id: UUID, *, status: str = "all", type: InterviewType | None = None
    ) -> list[InterviewView]:
        now = self._clock.now()
        items = await self._interviews.list(user_id, status=status, now=now, type=type)
        return [InterviewView(i, i.status(now)) for i in items]
