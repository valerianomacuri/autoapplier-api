import logging
from datetime import timedelta
from uuid import UUID

from autoapplier.application.dto.email import EmailRequest
from autoapplier.application.ports.agent import AgentRunner
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.ports.email_gateway import EmailGateway, GoogleCredentialsStore
from autoapplier.application.ports.message_artifacts import MessageArtifactStore
from autoapplier.application.use_cases.chat.conversations import (
    require_conversation,
    require_email_draft,
)
from autoapplier.application.use_cases.email._prepare import (
    EmailPreparer,
    audit,
    call_with_token_retry,
)
from autoapplier.domain.entities.email import SentResult
from autoapplier.domain.errors import Conflict, DomainError, UpstreamError, ValidationError
from autoapplier.domain.repositories.conversation_repository import ConversationRepository
from autoapplier.domain.repositories.idempotency_repository import IdempotencyRepository

logger = logging.getLogger(__name__)

IDEMPOTENCY_TTL = timedelta(hours=24)
MAX_KEY_LENGTH = 128


def _is_definitive_failure(exc: DomainError) -> bool:
    """True si el correo seguro NO salió (la clave se puede reutilizar)."""
    if isinstance(exc, UpstreamError):
        return exc.details.get("retryable") is True
    return True


class SendGmailEmail:
    def __init__(
        self,
        *,
        preparer: EmailPreparer,
        gateway: EmailGateway,
        credentials: GoogleCredentialsStore,
        idempotency: IdempotencyRepository,
        conversations: ConversationRepository,
        agent: AgentRunner,
        artifacts: MessageArtifactStore,
        clock: Clock,
        uow: UnitOfWork,
    ):
        self._preparer = preparer
        self._gateway = gateway
        self._credentials = credentials
        self._idempotency = idempotency
        self._conversations = conversations
        self._agent = agent
        self._artifacts = artifacts
        self._clock = clock
        self._uow = uow

    async def execute(
        self, user_id: UUID, request: EmailRequest, idempotency_key: str | None
    ) -> SentResult:
        key = (idempotency_key or "").strip()
        if not key or len(key) > MAX_KEY_LENGTH:
            raise ValidationError("El header Idempotency-Key es obligatorio (máx. 128 caracteres)")
        if request.conversation_id is not None:  # 404 antes de enviar si es ajena
            await require_conversation(self._conversations, user_id, request.conversation_id)
        email = await self._preparer.prepare(user_id, request)
        counts = {
            "recipients": len(email.to) + len(email.cc),
            "attachments": len(email.attachments),
        }

        now = self._clock.now()
        await self._idempotency.purge_older_than(now - IDEMPOTENCY_TTL)
        reserved = await self._idempotency.reserve(user_id, key, now)
        await self._uow.commit()
        if not reserved:
            stored = await self._idempotency.get_response(user_id, key)
            if stored is None:
                raise Conflict("Ya hay un envío en curso con esa Idempotency-Key")
            audit("send", user_id, **counts, result="replayed")
            return SentResult(message_id=stored["messageId"], thread_id=stored.get("threadId"))

        try:
            result = await call_with_token_retry(
                user_id, self._credentials, lambda: self._gateway.send(user_id, email)
            )
        except DomainError as exc:
            if _is_definitive_failure(exc):
                await self._idempotency.release(user_id, key)
                await self._uow.commit()
            audit("send", user_id, **counts, result=exc.code)
            raise

        await self._idempotency.complete(
            user_id, key, {"messageId": result.message_id, "threadId": result.thread_id}
        )
        await self._uow.commit()
        audit("send", user_id, **counts, result="ok")
        await self._record_sent(user_id, request, result)
        return result

    async def _record_sent(self, user_id: UUID, request: EmailRequest, result: SentResult) -> None:
        """Guarda en el Store la marca de envío con la instantánea del contenido enviado."""
        if request.conversation_id is None or not request.message_id:
            return
        sent = {
            "at": self._clock.now().isoformat(),
            "gmailMessageId": result.message_id,
            "draft": {"to": request.to, "subject": request.subject, "body": request.body},
        }
        try:  # el correo ya salió: un fallo aquí no debe convertirse en error de envío
            await require_email_draft(self._agent, request.conversation_id, request.message_id)
            await self._artifacts.save_sent(
                user_id, request.conversation_id, request.message_id, sent
            )
        except Exception:
            logger.warning("no se pudo registrar el envío del email", exc_info=True)
