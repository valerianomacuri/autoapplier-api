from typing import Protocol
from uuid import UUID

from ..entities.conversation import Conversation


class ConversationRepository(Protocol):
    async def add(self, conversation: Conversation) -> None: ...

    async def get(self, user_id: UUID, conversation_id: UUID) -> Conversation | None: ...

    async def list_by_user(self, user_id: UUID) -> list[Conversation]:
        """Orden descendente por `updated_at`."""
        ...

    async def update(self, conversation: Conversation) -> None: ...

    async def delete(self, user_id: UUID, conversation_id: UUID) -> bool: ...
