from uuid import UUID

from autoapplier.application.dto.email import EmailRequest
from autoapplier.application.ports.email_gateway import EmailGateway, GoogleCredentialsStore
from autoapplier.application.use_cases.email._prepare import (
    EmailPreparer,
    audit,
    call_with_token_retry,
)
from autoapplier.domain.entities.email import DraftResult
from autoapplier.domain.errors import DomainError


class CreateGmailDraft:
    def __init__(
        self,
        *,
        preparer: EmailPreparer,
        gateway: EmailGateway,
        credentials: GoogleCredentialsStore,
    ):
        self._preparer = preparer
        self._gateway = gateway
        self._credentials = credentials

    async def execute(self, user_id: UUID, request: EmailRequest) -> DraftResult:
        email = await self._preparer.prepare(user_id, request)
        counts = {
            "recipients": len(email.to) + len(email.cc),
            "attachments": len(email.attachments),
        }
        try:
            result = await call_with_token_retry(
                user_id, self._credentials, lambda: self._gateway.create_draft(user_id, email)
            )
        except DomainError as exc:
            audit("create_draft", user_id, **counts, result=exc.code)
            raise
        audit("create_draft", user_id, **counts, result="ok")
        return result
