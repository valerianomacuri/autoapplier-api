from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Evento del protocolo SSE (`04-api.md`): `event` es el tipo y `data` su payload JSON."""

    event: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ChatHistory:
    messages: list[dict[str, Any]]
    pending_interrupt: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class AgentUser:
    id: UUID
    name: str


class AgentRunner(Protocol):
    def stream_message(
        self, *, user: AgentUser, conversation_id: UUID, content: str
    ) -> AsyncIterator[AgentEvent]:
        """Procesa un mensaje del usuario. Lanza `ConversationBusy` al iniciar si hay otro run."""
        ...

    def stream_resume(
        self,
        *,
        user: AgentUser,
        conversation_id: UUID,
        interrupt_id: str,
        decision: Literal["approve", "reject"],
        edits: dict[str, Any] | None,
    ) -> AsyncIterator[AgentEvent]:
        """Reanuda el interrupt pendiente. Lanza `NoPendingInterrupt` si el id no coincide."""
        ...

    async def get_history(self, conversation_id: UUID) -> ChatHistory: ...

    async def delete_thread(self, conversation_id: UUID) -> None: ...

    async def mark_email_sent(
        self,
        *,
        user: AgentUser,
        conversation_id: UUID,
        message_id: str,
        sent_at: str,
        gmail_message_id: str,
    ) -> bool:
        """Añade `artifacts.emailSent` al mensaje del thread. False si el mensaje no existe.

        Si había un interrupt pendiente se re-emite con un `id` nuevo.
        """
        ...
