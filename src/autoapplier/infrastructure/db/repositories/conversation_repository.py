from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.conversation import Conversation
from autoapplier.infrastructure.db.models.conversation import ConversationModel


def _to_entity(m: ConversationModel) -> Conversation:
    return Conversation(
        id=m.id,
        user_id=m.user_id,
        title=m.title,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


class SqlConversationRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, conversation: Conversation) -> None:
        self._s.add(
            ConversationModel(
                id=conversation.id,
                user_id=conversation.user_id,
                title=conversation.title,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
            )
        )
        await self._s.flush()

    async def get(self, user_id: UUID, conversation_id: UUID) -> Conversation | None:
        m = (
            await self._s.execute(
                select(ConversationModel).where(
                    ConversationModel.id == conversation_id, ConversationModel.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def list_by_user(self, user_id: UUID) -> list[Conversation]:
        rows = (
            (
                await self._s.execute(
                    select(ConversationModel)
                    .where(ConversationModel.user_id == user_id)
                    .order_by(ConversationModel.updated_at.desc(), ConversationModel.id)
                )
            )
            .scalars()
            .all()
        )
        return [_to_entity(m) for m in rows]

    async def update(self, conversation: Conversation) -> None:
        await self._s.execute(
            update(ConversationModel)
            .where(
                ConversationModel.id == conversation.id,
                ConversationModel.user_id == conversation.user_id,
            )
            .values(title=conversation.title, updated_at=conversation.updated_at)
        )

    async def delete(self, user_id: UUID, conversation_id: UUID) -> bool:
        result = await self._s.execute(
            delete(ConversationModel).where(
                ConversationModel.id == conversation_id, ConversationModel.user_id == user_id
            )
        )
        return result.rowcount > 0
