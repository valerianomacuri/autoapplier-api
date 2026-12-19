import logging
from uuid import UUID

from autoapplier.application.ports.email_gateway import GoogleCredentialsStore
from autoapplier.application.ports.mailbox_gateway import MailboxGateway
from autoapplier.application.use_cases.email._prepare import call_with_token_retry
from autoapplier.domain.entities.email import EmailSummary
from autoapplier.domain.errors import DomainError, GmailNotConnected

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
MAX_LIST_RESULTS = 20
DEFAULT_LIST_RESULTS = 10
MAX_QUERY_CHARS = 200

logger = logging.getLogger(__name__)


class ListEmails:
    """Lista correos del buzón (solo lectura, solo metadatos). El agente puede llamarlo sin
    confirmación porque no tiene efectos."""

    def __init__(self, *, mailbox: MailboxGateway, credentials: GoogleCredentialsStore):
        self._mailbox = mailbox
        self._credentials = credentials

    async def execute(
        self, user_id: UUID, *, query: str = "", max_results: int = DEFAULT_LIST_RESULTS
    ) -> list[EmailSummary]:
        if not await self._credentials.is_connected(user_id):
            raise GmailNotConnected()
        if not await self._credentials.has_scope(user_id, GMAIL_READONLY_SCOPE):
            # conectó Gmail antes de que existiera el permiso de lectura: debe volver a consentir
            raise GmailNotConnected(details={"reason": "missing_scope"})
        query = query.strip()[:MAX_QUERY_CHARS]
        limit = max(1, min(max_results, MAX_LIST_RESULTS))
        try:
            emails = await call_with_token_retry(
                user_id,
                self._credentials,
                lambda: self._mailbox.list_emails(user_id, query=query, max_results=limit),
            )
        except DomainError as exc:
            _audit(user_id, exc.code)
            raise
        _audit(user_id, "ok", count=len(emails))
        return emails


def _audit(user_id: UUID, result: str, *, count: int = 0) -> None:
    """Auditoría sin la consulta ni el contenido de los correos."""
    logger.info(
        "email_audit",
        extra={"audit_action": "list", "user_id": str(user_id), "count": count, "result": result},
    )
