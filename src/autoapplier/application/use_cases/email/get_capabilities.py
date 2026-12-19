import logging
from uuid import UUID

from autoapplier.application.ports.email_gateway import EmailGateway, GoogleCredentialsStore
from autoapplier.application.use_cases.email._prepare import MAX_ATTACHMENT_MB
from autoapplier.application.use_cases.email.list_emails import GMAIL_READONLY_SCOPE
from autoapplier.domain.entities.email import EmailCapabilities
from autoapplier.domain.errors import DomainError

logger = logging.getLogger(__name__)


class GetEmailCapabilities:
    def __init__(self, *, credentials: GoogleCredentialsStore, gateway: EmailGateway):
        self._credentials = credentials
        self._gateway = gateway

    async def execute(self, user_id: UUID) -> EmailCapabilities:
        if not await self._credentials.is_connected(user_id):
            return EmailCapabilities(False, False, False, False, MAX_ATTACHMENT_MB)
        try:
            caps = await self._gateway.capabilities(user_id)
        except DomainError:
            # el gateway falla: la UI sigue cargando, pero sin acciones de email disponibles
            logger.warning("email capabilities no disponibles", extra={"user_id": str(user_id)})
            return EmailCapabilities(True, False, False, False, MAX_ATTACHMENT_MB)
        return EmailCapabilities(
            gmail_connected=True,
            can_create_draft=caps.can_create_draft,
            can_send=caps.can_send,
            supports_attachments=caps.draft_supports_attachments,
            max_attachment_mb=MAX_ATTACHMENT_MB,
            can_list_emails=await self._credentials.has_scope(user_id, GMAIL_READONLY_SCOPE),
        )
