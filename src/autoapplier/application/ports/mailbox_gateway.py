from typing import Protocol
from uuid import UUID

from autoapplier.domain.entities.email import EmailSummary, OutgoingEmail, SentResult


class MailboxGateway(Protocol):
    """Buzón del usuario a través del MCP oficial de Gmail (`docs/specs/07-gmail.md`).

    Solo lo usa el agente: listar es de solo lectura y el envío exige antes la confirmación del
    usuario (`confirm_send_email`).
    """

    async def list_emails(
        self, user_id: UUID, *, query: str, max_results: int
    ) -> list[EmailSummary]:
        """Lanza `GoogleTokenRejected` ante 401, `UpstreamError` en otros fallos."""
        ...

    async def send_email(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        """Sin reintentos automáticos tras llegar al servidor (riesgo de doble envío)."""
        ...
