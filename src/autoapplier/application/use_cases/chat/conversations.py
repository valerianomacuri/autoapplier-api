from typing import Any
from uuid import UUID, uuid4

from autoapplier.application.ports.agent import AgentRunner, ChatHistory
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.ports.message_artifacts import MessageArtifactStore, StoredArtifacts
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
        self,
        *,
        conversations: ConversationRepository,
        agent: AgentRunner,
        artifacts: MessageArtifactStore,
        uow: UnitOfWork,
    ):
        self._conversations = conversations
        self._agent = agent
        self._artifacts = artifacts
        self._uow = uow

    async def execute(self, user_id: UUID, conversation_id: UUID) -> None:
        await require_conversation(self._conversations, user_id, conversation_id)
        await self._conversations.delete(user_id, conversation_id)
        await self._uow.commit()
        await self._agent.delete_thread(conversation_id)
        await self._artifacts.delete_for_conversation(user_id, conversation_id)


def merge_stored_artifacts(
    messages: list[dict[str, Any]], stored: StoredArtifacts
) -> list[dict[str, Any]]:
    """Mezcla los artifacts guardados fuera del grafo (borrador editado, marca de envío) sobre los
    del checkpoint. Si el correo ya se envió, el `emailDraft` mostrado es la instantánea enviada:
    una edición tardía no puede pisar el texto que salió."""
    result = []
    for message in messages:
        saved = stored.get(message.get("id", ""))
        if not saved:
            result.append(message)
            continue
        artifacts = dict(message.get("artifacts") or {})
        base = artifacts.get("emailDraft") or {}
        if sent := saved.get("emailSent"):
            artifacts["emailDraft"] = {**base, **sent["draft"]}
            artifacts["emailSent"] = {"at": sent["at"], "gmailMessageId": sent["gmailMessageId"]}
        elif draft := saved.get("emailDraft"):
            artifacts["emailDraft"] = {**base, **draft}
        result.append({**message, "artifacts": artifacts})
    return result


def latest_email_draft(
    messages: list[dict[str, Any]], stored: StoredArtifacts
) -> tuple[str, dict[str, Any]] | None:
    """`(message_id, draft)` del último `emailDraft` de la conversación aún sin enviar.

    `messages` son dicts `{"id", "artifacts"}` en orden cronológico; el borrador ya incluye las
    ediciones guardadas fuera del grafo (`merge_stored_artifacts`). Un borrador enviado se salta:
    «el último» es siempre uno que todavía puede salir.
    """
    for message in reversed(merge_stored_artifacts(messages, stored)):
        artifacts = message.get("artifacts") or {}
        if (draft := artifacts.get("emailDraft")) and "emailSent" not in artifacts:
            return message["id"], draft
    return None


class GetHistory:
    def __init__(
        self,
        *,
        conversations: ConversationRepository,
        agent: AgentRunner,
        artifacts: MessageArtifactStore,
    ):
        self._conversations = conversations
        self._agent = agent
        self._artifacts = artifacts

    async def execute(self, user_id: UUID, conversation_id: UUID) -> ChatHistory:
        await require_conversation(self._conversations, user_id, conversation_id)
        history = await self._agent.get_history(conversation_id)
        stored = await self._artifacts.list_for_conversation(user_id, conversation_id)
        if not stored:
            return history
        messages = merge_stored_artifacts(history.messages, stored)
        return ChatHistory(messages=messages, pending_interrupt=history.pending_interrupt)


async def require_email_draft(agent: AgentRunner, conversation_id: UUID, message_id: str) -> None:
    """404 si el mensaje no existe en el thread o no tiene `emailDraft`."""
    history = await agent.get_history(conversation_id)
    message = next((m for m in history.messages if m.get("id") == message_id), None)
    if message is None or "emailDraft" not in (message.get("artifacts") or {}):
        raise NotFound("Borrador no encontrado", code="MESSAGE_NOT_FOUND")


class UpdateEmailDraft:
    """Persiste las ediciones del usuario (to, subject, body) en el Store, fuera del grafo."""

    def __init__(
        self,
        *,
        conversations: ConversationRepository,
        agent: AgentRunner,
        artifacts: MessageArtifactStore,
    ):
        self._conversations = conversations
        self._agent = agent
        self._artifacts = artifacts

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
        await require_email_draft(self._agent, conversation_id, message_id)
        stored = await self._artifacts.get_for_message(user_id, conversation_id, message_id)
        if "emailSent" in stored:
            raise EmailAlreadySent()
        await self._artifacts.save_draft(
            user_id, conversation_id, message_id, {"to": to, "subject": subject, "body": body}
        )
