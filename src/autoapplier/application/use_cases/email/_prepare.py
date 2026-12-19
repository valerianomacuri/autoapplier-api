import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from autoapplier.application.dto.email import EmailRequest
from autoapplier.application.ports.email_gateway import EmailContentGuard, GoogleCredentialsStore
from autoapplier.application.ports.knowledge import FileStorage
from autoapplier.domain.entities.email import EmailAttachment, OutgoingEmail
from autoapplier.domain.errors import (
    FileTooLarge,
    GmailNotConnected,
    GoogleTokenRejected,
    NotFound,
    UnsupportedFileType,
    ValidationError,
)
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)
from autoapplier.domain.value_objects.knowledge import DocumentStatus

logger = logging.getLogger(__name__)

MAX_ATTACHMENT_MB = 25
MAX_ATTACHMENT_BYTES = MAX_ATTACHMENT_MB * 1024 * 1024
MAX_RECIPIENTS = 5
MAX_SUBJECT_CHARS = 200
MAX_BODY_CHARS = 20_000
PDF_MIME = "application/pdf"


def audit(action: str, user_id: UUID, *, recipients: int, attachments: int, result: str) -> None:
    """Log de auditoría: nunca incluye asunto, cuerpo ni direcciones."""
    logger.info(
        "email_audit",
        extra={
            "audit_action": action,
            "user_id": str(user_id),
            "recipients": recipients,
            "attachments": attachments,
            "result": result,
        },
    )


async def call_with_token_retry[T](
    user_id: UUID, credentials: GoogleCredentialsStore, call: Callable[[], Awaitable[T]]
) -> T:
    """401 de Google → renueva el access token y reintenta una vez; si persiste, desconecta."""
    try:
        return await call()
    except GoogleTokenRejected:
        credentials.invalidate_access_token(user_id)
    try:
        return await call()
    except GoogleTokenRejected as exc:
        raise GmailNotConnected() from exc


def _check_addresses(label: str, addresses: list[str], *, minimum: int) -> None:
    if not minimum <= len(addresses) <= MAX_RECIPIENTS:
        raise ValidationError(f"«{label}» debe tener entre {minimum} y {MAX_RECIPIENTS} correos")
    for address in addresses:
        if not address or any(c in address for c in "\r\n,;<> "):
            raise ValidationError(f"Correo inválido en «{label}»")


def validate_email_content(request: EmailRequest, guard: EmailContentGuard) -> str:
    """Valida destinatarios, asunto, cuerpo y guardrail de salida (sin adjuntos ni DB).

    Devuelve el asunto normalizado. Lanza `ValidationError`; es lo que el agente comprueba
    **antes** de pedir el permiso de envío, para no pedir permiso por algo que no se puede enviar.
    """
    subject = request.subject.strip()
    if not 1 <= len(subject) <= MAX_SUBJECT_CHARS or "\r" in subject or "\n" in subject:
        raise ValidationError(f"El asunto debe tener entre 1 y {MAX_SUBJECT_CHARS} caracteres")
    if not 1 <= len(request.body.strip()) <= MAX_BODY_CHARS:
        raise ValidationError(f"El cuerpo debe tener entre 1 y {MAX_BODY_CHARS} caracteres")
    _check_addresses("Para", request.to, minimum=1)
    _check_addresses("CC", request.cc, minimum=0)

    if problems := guard.check(subject=subject, body=request.body):
        raise ValidationError(
            "El email no pasó la validación de contenido", details={"problems": problems}
        )
    return subject


class EmailPreparer:
    """Valida un `EmailRequest` y lo convierte en `OutgoingEmail` (con adjuntos en base64)."""

    def __init__(
        self,
        *,
        documents: KnowledgeDocumentRepository,
        storage: FileStorage,
        guard: EmailContentGuard,
    ):
        self._documents = documents
        self._storage = storage
        self._guard = guard

    async def prepare(self, user_id: UUID, request: EmailRequest) -> OutgoingEmail:
        subject = validate_email_content(request, self._guard)
        attachments = await self._load_attachments(user_id, request.attachment_document_ids)
        return OutgoingEmail(
            to=list(request.to),
            cc=list(request.cc),
            subject=subject,
            body=request.body,
            attachments=attachments,
        )

    async def _load_attachments(
        self, user_id: UUID, document_ids: list[UUID]
    ) -> list[EmailAttachment]:
        documents = []
        total = 0
        for document_id in dict.fromkeys(document_ids):
            doc = await self._documents.get(user_id, document_id)  # filtra por user_id
            if doc is None:
                raise NotFound("Documento no encontrado", code="DOCUMENT_NOT_FOUND")
            if doc.mime_type != PDF_MIME:
                raise UnsupportedFileType("Solo se pueden adjuntar archivos PDF")
            if doc.status != DocumentStatus.READY:
                raise ValidationError(f"El documento «{doc.filename}» aún no está listo")
            total += doc.size_bytes
            documents.append(doc)
        if total > MAX_ATTACHMENT_BYTES:
            raise FileTooLarge(f"Los adjuntos superan los {MAX_ATTACHMENT_MB} MB")

        attachments = []
        for doc in documents:
            path = self._storage.resolve(doc.storage_path)
            data = await asyncio.to_thread(path.read_bytes)
            attachments.append(
                EmailAttachment(
                    filename=doc.filename,
                    mime_type=PDF_MIME,
                    content_base64=base64.b64encode(data).decode("ascii"),
                )
            )
        return attachments
