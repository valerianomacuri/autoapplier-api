from datetime import datetime
from typing import Protocol
from uuid import UUID

from ..entities.interview import Interview
from ..value_objects.interview_type import InterviewType


class InterviewRepository(Protocol):
    async def add(self, interview: Interview) -> None: ...

    async def get(self, user_id: UUID, interview_id: UUID) -> Interview | None: ...

    async def update(self, interview: Interview) -> None: ...

    async def delete(self, user_id: UUID, interview_id: UUID) -> bool: ...

    async def list(
        self,
        user_id: UUID,
        *,
        status: str,
        now: datetime,
        type: InterviewType | None,
    ) -> list[Interview]:
        """status: upcoming (asc) | past (desc) | all (desc)."""
        ...
