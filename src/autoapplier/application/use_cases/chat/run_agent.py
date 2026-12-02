from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID

from autoapplier.application.ports.agent import AgentEvent, AgentRunner, AgentUser
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.use_cases.chat.conversations import require_conversation
from autoapplier.domain.entities.conversation import DEFAULT_CONVERSATION_TITLE
from autoapplier.domain.entities.user import User
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.repositories.conversation_repository import ConversationRepository

TITLE_CHARS = 60


class SendMessage:
    """Valida propiedad, titula la conversación y devuelve el stream de eventos del run.

    Los cambios en DB se confirman *antes* de devolver el stream (la sesión HTTP puede cerrarse
    mientras se transmite).
    """

    def __init__(
        self,
        *,
        conversations: ConversationRepository,
        agent: AgentRunner,
        clock: Clock,
        uow: UnitOfWork,
    ):
        self._conversations = conversations
        self._agent = agent
        self._clock = clock
        self._uow = uow

    async def execute(
        self, user: User, conversation_id: UUID, content: str
    ) -> AsyncIterator[AgentEvent]:
        if not content.strip():
            raise ValidationError("El mensaje no puede estar vacío")
        conversation = await require_conversation(self._conversations, user.id, conversation_id)
        if conversation.title == DEFAULT_CONVERSATION_TITLE:
            conversation.title = " ".join(content.split())[:TITLE_CHARS]
        conversation.updated_at = self._clock.now()
        await self._conversations.update(conversation)
        await self._uow.commit()
        return self._agent.stream_message(
            user=AgentUser(id=user.id, name=user.name, email=user.email),
            conversation_id=conversation_id,
            content=content,
        )


class ResumeConversation:
    def __init__(
        self,
        *,
        conversations: ConversationRepository,
        agent: AgentRunner,
        clock: Clock,
        uow: UnitOfWork,
    ):
        self._conversations = conversations
        self._agent = agent
        self._clock = clock
        self._uow = uow

    async def execute(
        self,
        user: User,
        conversation_id: UUID,
        *,
        interrupt_id: str,
        decision: Literal["approve", "reject"],
        edits: dict[str, Any] | None,
    ) -> AsyncIterator[AgentEvent]:
        conversation = await require_conversation(self._conversations, user.id, conversation_id)
        conversation.updated_at = self._clock.now()
        await self._conversations.update(conversation)
        await self._uow.commit()
        return self._agent.stream_resume(
            user=AgentUser(id=user.id, name=user.name, email=user.email),
            conversation_id=conversation_id,
            interrupt_id=interrupt_id,
            decision=decision,
            edits=edits,
        )
