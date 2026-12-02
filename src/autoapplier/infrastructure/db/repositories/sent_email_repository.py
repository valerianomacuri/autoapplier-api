from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.repositories.sent_email_repository import SentEmail
from autoapplier.infrastructure.db.models.sent_email import SentEmailModel as Model


class SqlSentEmailRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def record(self, conversation_id: UUID, message_id: str, email: SentEmail) -> None:
        values = {"gmail_message_id": email.gmail_message_id, "sent_at": email.sent_at}
        stmt = (
            pg_insert(Model)
            .values(conversation_id=conversation_id, message_id=message_id, **values)
            .on_conflict_do_update(
                index_elements=[Model.conversation_id, Model.message_id], set_=values
            )
        )
        await self._s.execute(stmt)

    async def list_for_conversation(self, conversation_id: UUID) -> dict[str, SentEmail]:
        rows = await self._s.execute(
            select(Model.message_id, Model.gmail_message_id, Model.sent_at).where(
                Model.conversation_id == conversation_id
            )
        )
        return {m: SentEmail(gmail_message_id=g, sent_at=t) for m, g, t in rows}
