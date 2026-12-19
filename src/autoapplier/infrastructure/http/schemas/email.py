from uuid import UUID

from pydantic import EmailStr, Field

from autoapplier.application.dto.email import EmailRequest
from autoapplier.domain.entities.email import DraftResult, EmailCapabilities, SentResult
from autoapplier.infrastructure.http.schemas.auth import CamelModel


class EmailRequestBody(CamelModel):
    to: list[EmailStr] = Field(min_length=1, max_length=5)
    cc: list[EmailStr] = Field(default_factory=list, max_length=5)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    attachment_document_ids: list[UUID] = Field(default_factory=list)
    conversation_id: UUID | None = None
    message_id: str | None = Field(default=None, max_length=100)

    def to_dto(self) -> EmailRequest:
        return EmailRequest(
            to=[str(a) for a in self.to],
            cc=[str(a) for a in self.cc],
            subject=self.subject,
            body=self.body,
            attachment_document_ids=self.attachment_document_ids,
            conversation_id=self.conversation_id,
            message_id=self.message_id,
        )


class EmailCapabilitiesOut(CamelModel):
    gmail_connected: bool
    can_send: bool
    can_create_draft: bool
    supports_attachments: bool
    max_attachment_mb: int
    can_list_emails: bool

    @classmethod
    def from_domain(cls, c: EmailCapabilities) -> "EmailCapabilitiesOut":
        return cls(
            gmail_connected=c.gmail_connected,
            can_send=c.can_send,
            can_create_draft=c.can_create_draft,
            supports_attachments=c.supports_attachments,
            max_attachment_mb=c.max_attachment_mb,
            can_list_emails=c.can_list_emails,
        )


class DraftOut(CamelModel):
    draft_id: str
    view_url: str

    @classmethod
    def from_domain(cls, r: DraftResult) -> "DraftOut":
        return cls(draft_id=r.draft_id, view_url=r.view_url)


class SentOut(CamelModel):
    message_id: str
    thread_id: str | None

    @classmethod
    def from_domain(cls, r: SentResult) -> "SentOut":
        return cls(message_id=r.message_id, thread_id=r.thread_id)
