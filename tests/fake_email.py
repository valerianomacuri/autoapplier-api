"""EmailGateway falso para los tests de integración de `/email/*`."""

from dataclasses import dataclass, field
from uuid import UUID

from autoapplier.domain.entities.email import (
    DraftResult,
    GatewayCapabilities,
    OutgoingEmail,
    SentResult,
)


@dataclass
class FakeEmailGateway:
    caps: GatewayCapabilities = field(
        default_factory=lambda: GatewayCapabilities(True, True, True, False)
    )
    drafts: list[tuple[UUID, OutgoingEmail]] = field(default_factory=list)
    sent: list[tuple[UUID, OutgoingEmail]] = field(default_factory=list)
    # excepciones a lanzar (una por llamada, en orden) antes de tener éxito
    draft_failures: list[Exception] = field(default_factory=list)
    send_failures: list[Exception] = field(default_factory=list)
    send_attempts: int = 0

    async def capabilities(self, user_id: UUID) -> GatewayCapabilities:
        return self.caps

    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult:
        if self.draft_failures:
            raise self.draft_failures.pop(0)
        self.drafts.append((user_id, email))
        return DraftResult(draft_id="draft-1", view_url="https://mail.google.com/draft-1")

    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        self.send_attempts += 1
        if self.send_failures:
            raise self.send_failures.pop(0)
        self.sent.append((user_id, email))
        return SentResult(message_id=f"msg-{len(self.sent)}", thread_id="thr-1")
