import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from autoapplier.application.dto.email import EmailRequest
from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.ports.email_gateway import GoogleCredentialsStore
from autoapplier.application.ports.mailbox_gateway import MailboxGateway
from autoapplier.application.ports.message_artifacts import MessageArtifactStore
from autoapplier.application.use_cases.chat.conversations import latest_email_draft
from autoapplier.application.use_cases.email._prepare import (
    EmailPreparer,
    audit,
    call_with_token_retry,
)
from autoapplier.application.use_cases.email.send_gmail_email import (
    IDEMPOTENCY_TTL,
    _is_definitive_failure,
)
from autoapplier.domain.entities.email import SentResult
from autoapplier.domain.errors import Conflict, DomainError, GmailNotConnected, NoEmailDraft
from autoapplier.domain.repositories.idempotency_repository import IdempotencyRepository

logger = logging.getLogger(__name__)


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(v).strip() for v in value or [] if str(v).strip()]


def draft_to_request(conversation_id: UUID, message_id: str, draft: dict[str, Any]) -> EmailRequest:
    return EmailRequest(
        to=_as_list(draft.get("to")),
        cc=_as_list(draft.get("cc")),
        subject=str(draft.get("subject") or ""),
        body=str(draft.get("body") or ""),
        conversation_id=conversation_id,
        message_id=message_id,
    )


def content_hash(request: EmailRequest) -> str:
    """Huella del contenido que verá y aprobará el usuario (destinatarios, asunto y cuerpo)."""
    raw = json.dumps([request.to, request.cc, request.subject, request.body], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class LoadLastDraft:
    """Resuelve «el último draft» de la conversación (con las ediciones guardadas)."""

    def __init__(self, *, artifacts: MessageArtifactStore):
        self._artifacts = artifacts

    async def execute(
        self, user_id: UUID, conversation_id: UUID, messages: list[dict[str, Any]]
    ) -> EmailRequest:
        stored = await self._artifacts.list_for_conversation(user_id, conversation_id)
        found = latest_email_draft(messages, stored)
        if found is None:
            raise NoEmailDraft()
        message_id, draft = found
        return draft_to_request(conversation_id, message_id, draft)


class SendLastDraft:
    """Envía por el MCP de Gmail el borrador que el usuario acaba de confirmar.

    No decide qué enviar: recibe el `EmailRequest` ya resuelto por `LoadLastDraft` y aprobado en
    la tarjeta de confirmación. Es idempotente por (conversación, mensaje, contenido).
    """

    def __init__(
        self,
        *,
        preparer: EmailPreparer,
        mailbox: MailboxGateway,
        credentials: GoogleCredentialsStore,
        idempotency: IdempotencyRepository,
        artifacts: MessageArtifactStore,
        clock: Clock,
        uow: UnitOfWork,
    ):
        self._preparer = preparer
        self._mailbox = mailbox
        self._credentials = credentials
        self._idempotency = idempotency
        self._artifacts = artifacts
        self._clock = clock
        self._uow = uow

    async def execute(self, user_id: UUID, request: EmailRequest) -> SentResult:
        if not await self._credentials.is_connected(user_id):
            raise GmailNotConnected()
        email = await self._preparer.prepare(user_id, request)
        counts = {
            "recipients": len(email.to) + len(email.cc),
            "attachments": len(email.attachments),
        }
        scope = f"{request.conversation_id}:{request.message_id}:{content_hash(request)}"
        key = "agent:" + hashlib.sha256(scope.encode()).hexdigest()

        now = self._clock.now()
        await self._idempotency.purge_older_than(now - IDEMPOTENCY_TTL)
        reserved = await self._idempotency.reserve(user_id, key, now)
        await self._uow.commit()
        if not reserved:
            stored = await self._idempotency.get_response(user_id, key)
            if stored is None:
                raise Conflict("Ya hay un envío en curso de este correo")
            audit("send_mcp", user_id, **counts, result="replayed")
            return SentResult(message_id=stored["messageId"], thread_id=stored.get("threadId"))

        try:
            result = await call_with_token_retry(
                user_id, self._credentials, lambda: self._mailbox.send_email(user_id, email)
            )
        except DomainError as exc:
            if _is_definitive_failure(exc):
                await self._idempotency.release(user_id, key)
                await self._uow.commit()
            audit("send_mcp", user_id, **counts, result=exc.code)
            raise

        await self._idempotency.complete(
            user_id, key, {"messageId": result.message_id, "threadId": result.thread_id}
        )
        await self._uow.commit()
        audit("send_mcp", user_id, **counts, result="ok")
        await self._record_sent(user_id, request, result)
        return result

    async def _record_sent(self, user_id: UUID, request: EmailRequest, result: SentResult) -> None:
        """Marca el borrador como enviado (instantánea). Un fallo aquí no revierte el envío."""
        if request.conversation_id is None or not request.message_id:
            return
        sent = {
            "at": self._clock.now().isoformat(),
            "gmailMessageId": result.message_id,
            "draft": {"to": request.to, "subject": request.subject, "body": request.body},
        }
        try:
            await self._artifacts.save_sent(
                user_id, request.conversation_id, request.message_id, sent
            )
        except Exception:
            logger.warning("no se pudo registrar el envío del email", exc_info=True)
