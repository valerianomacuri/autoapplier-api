from uuid import UUID, uuid4

from autoapplier.application.ports.agent import AgentRunner, AgentUser, ChatHistory
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.domain.entities.conversation import DEFAULT_CONVERSATION_TITLE, Conversation
from autoapplier.domain.errors import EmailAlreadySent, NotFound, ValidationError
from autoapplier.domain.repositories.conversation_repository import ConversationRepository

MAX_TITLE_LENGTH = 200


async def require_conversation(
    conversations: ConversationRepository, user_id: UUID, conversation_id: UUID
) -> Conversation:
    """404 también para conversaciones de otro usuario."""
    conversation = await conversations.get(user_id, conversation_id)
    if conversation is None:
        raise NotFound("Conversación no encontrada", code="CONVERSATION_NOT_FOUND")
    return conversation


class CreateConversation:
    def __init__(self, *, conversations: ConversationRepository, clock: Clock, uow: UnitOfWork):
        self._conversations = conversations
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID) -> Conversation:
        now = self._clock.now()
        conversation = Conversation(
            id=uuid4(),
            user_id=user_id,
            title=DEFAULT_CONVERSATION_TITLE,
            created_at=now,
            updated_at=now,
        )
        await self._conversations.add(conversation)
        await self._uow.commit()
        return conversation


class ListConversations:
    def __init__(self, *, conversations: ConversationRepository):
        self._conversations = conversations

    async def execute(self, user_id: UUID) -> list[Conversation]:
        return await self._conversations.list_by_user(user_id)


class RenameConversation:
    def __init__(self, *, conversations: ConversationRepository, clock: Clock, uow: UnitOfWork):
        self._conversations = conversations
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, conversation_id: UUID, title: str) -> Conversation:
        title = title.strip()
        if not title or len(title) > MAX_TITLE_LENGTH:
            raise ValidationError(f"El título debe tener entre 1 y {MAX_TITLE_LENGTH} caracteres")
        conversation = await require_conversation(self._conversations, user_id, conversation_id)
        conversation.title = title
        conversation.updated_at = self._clock.now()
        await self._conversations.update(conversation)
        await self._uow.commit()
        return conversation


class DeleteConversation:
    def __init__(
        self, *, conversations: ConversationRepository, agent: AgentRunner, uow: UnitOfWork
    ):
        self._conversations = conversations
        self._agent = agent
        self._uow = uow

    async def execute(self, user_id: UUID, conversation_id: UUID) -> None:
        await require_conversation(self._conversations, user_id, conversation_id)
        await self._conversations.delete(user_id, conversation_id)
        await self._uow.commit()
        await self._agent.delete_thread(conversation_id)


class GetHistory:
    def __init__(self, *, conversations: ConversationRepository, agent: AgentRunner):
        self._conversations = conversations
        self._agent = agent

    async def execute(self, user_id: UUID, conversation_id: UUID) -> ChatHistory:
        await require_conversation(self._conversations, user_id, conversation_id)
        return await self._agent.get_history(conversation_id)


class UpdateEmailDraft:
    """Persiste en el artifact `emailDraft` las ediciones del usuario (to, subject, body)."""

    def __init__(self, *, conversations: ConversationRepository, agent: AgentRunner):
        self._conversations = conversations
        self._agent = agent

    async def execute(
        self,
        user_id: UUID,
        conversation_id: UUID,
        message_id: str,
        *,
        to: list[str],
        subject: str,
        body: str,
    ) -> None:
        await require_conversation(self._conversations, user_id, conversation_id)
        history = await self._agent.get_history(conversation_id)
        message = next((m for m in history.messages if m.get("id") == message_id), None)
        artifacts = (message or {}).get("artifacts") or {}
        if message is None or "emailDraft" not in artifacts:
            raise NotFound("Borrador no encontrado", code="MESSAGE_NOT_FOUND")
        if "emailSent" in artifacts:
            raise EmailAlreadySent()
        await self._agent.update_message_artifacts(
            user=AgentUser(id=user_id, name=""),
            conversation_id=conversation_id,
            message_id=message_id,
            patch={"emailDraft": {"to": to, "subject": subject, "body": body}},
        )
