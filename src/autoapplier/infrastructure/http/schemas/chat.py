from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from autoapplier.domain.entities.conversation import Conversation
from autoapplier.infrastructure.http.schemas.auth import CamelModel
from autoapplier.infrastructure.http.schemas.jobs import JobPatch

MAX_MESSAGE_CHARS = 60_000  # el guardrail bloquea con explicación > 30 000


class ConversationOut(CamelModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, c: Conversation) -> "ConversationOut":
        return cls(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)


class RenameConversationBody(CamelModel):
    title: str = Field(min_length=1, max_length=200)


class SendMessageBody(CamelModel):
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class JobEdits(JobPatch):
    """`Partial<JobPostingInput>` del contrato; reutiliza los campos de `JobPatch`."""

    def to_state_edits(self) -> dict[str, Any]:
        """Solo lo enviado, en snake_case y JSON-friendly (el estado del grafo es serializable).
        `null` en un campo requerido se ignora (igual que en PATCH /jobs)."""
        dumped = self.model_dump(mode="json", exclude_unset=True)
        return {k: v for k, v in dumped.items() if not (v is None and k in self._NOT_NULLABLE)}


class UpdateEmailDraftBody(CamelModel):
    """Autoguardado del borrador: sin validación estricta de emails (el usuario aún escribe)."""

    to: list[str] = Field(default_factory=list, max_length=5)
    subject: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=20_000)


class ResumeBody(CamelModel):
    interrupt_id: str = Field(min_length=1, max_length=200)
    decision: Literal["approve", "reject"]
    edits: JobEdits | None = None
    # `confirm_send_email`: huella del contenido que el usuario vio al aprobar. Si el borrador
    # cambió mientras tanto, el agente vuelve a pedir confirmación en vez de enviar otra cosa.
    content_hash: str | None = Field(default=None, min_length=64, max_length=64)

    def to_resume_edits(self) -> dict[str, Any] | None:
        if self.edits:
            return self.edits.to_state_edits()
        return {"contentHash": self.content_hash} if self.content_hash else None


class MessageErrorOut(CamelModel):
    code: str
    retryable: bool


class ChatMessageOut(CamelModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: str | None = None
    artifacts: dict[str, Any] | None = None
    error: MessageErrorOut | None = None  # solo en mensajes de error del run (botón «Reintentar»)


class InterruptOut(CamelModel):
    id: str
    type: Literal["confirm_save_job", "confirm_send_email"]
    payload: dict[str, Any]


class HistoryOut(CamelModel):
    messages: list[ChatMessageOut]
    pending_interrupt: InterruptOut | None
