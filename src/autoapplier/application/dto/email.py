from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True, slots=True)
class EmailRequest:
    to: list[str]
    subject: str
    body: str
    cc: list[str] = field(default_factory=list)
    attachment_document_ids: list[UUID] = field(default_factory=list)
    conversation_id: UUID | None = None
    message_id: str | None = None
