from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class SentEmail:
    gmail_message_id: str
    sent_at: datetime


class SentEmailRepository(Protocol):
    async def record(self, conversation_id: UUID, message_id: str, email: SentEmail) -> None:
        """Marca el mensaje como enviado. Un reenvío sustituye al anterior."""
        ...

    async def list_for_conversation(self, conversation_id: UUID) -> dict[str, SentEmail]:
        """`message_id` → envío, para todos los mensajes enviados de la conversación."""
        ...
