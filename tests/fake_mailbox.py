"""MailboxGateway falso (MCP de Gmail) para los tests del agente."""

from dataclasses import dataclass, field
from uuid import UUID

from autoapplier.domain.entities.email import EmailSummary, OutgoingEmail, SentResult


def summary(n: int = 1, **kw: str) -> EmailSummary:
    base = {
        "id": f"m{n}",
        "thread_id": f"t{n}",
        "sender": "Recruiter <jobs@acme.io>",
        "subject": f"Entrevista {n}",
        "date": "Mon, 07 Dec 2026 10:00:00 +0000",
        "snippet": "Hola, nos gustaría conversar contigo.",
    }
    return EmailSummary(**(base | kw))


@dataclass
class FakeMailboxGateway:
    emails: list[EmailSummary] = field(default_factory=lambda: [summary(1), summary(2)])
    sent: list[tuple[UUID, OutgoingEmail]] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    list_failures: list[Exception] = field(default_factory=list)
    send_failures: list[Exception] = field(default_factory=list)
    send_attempts: int = 0

    async def list_emails(
        self, user_id: UUID, *, query: str, max_results: int
    ) -> list[EmailSummary]:
        if self.list_failures:
            raise self.list_failures.pop(0)
        self.queries.append(query)
        return self.emails[:max_results]

    async def send_email(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        self.send_attempts += 1
        if self.send_failures:
            raise self.send_failures.pop(0)
        self.sent.append((user_id, email))
        return SentResult(message_id=f"mcp-{len(self.sent)}", thread_id="thr-mcp")
