import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from email.message import EmailMessage
from typing import Any
from uuid import UUID

import httpx

from autoapplier.application.ports.email_gateway import GoogleCredentialsStore
from autoapplier.domain.entities.email import (
    DraftResult,
    GatewayCapabilities,
    OutgoingEmail,
    SentResult,
)
from autoapplier.domain.errors import GoogleTokenRejected, UpstreamError, ValidationError

logger = logging.getLogger(__name__)

API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

_AMBIGUOUS_MESSAGE = "No se pudo confirmar la respuesta de Gmail; revisa tu carpeta de enviados"


def draft_fallback_url(message_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#drafts?compose={message_id}"


def build_raw_message(email: OutgoingEmail) -> str:
    """Correo MIME (texto plano UTF-8 + adjuntos) en base64url, el formato `raw` de la Gmail API."""
    message = EmailMessage()
    try:
        message["To"] = ", ".join(email.to)
        if email.cc:
            message["Cc"] = ", ".join(email.cc)
        message["Subject"] = email.subject
    except ValueError as exc:  # saltos de línea u otros caracteres no válidos en una cabecera
        raise ValidationError("El correo contiene cabeceras inválidas") from exc
    message.set_content(email.body)
    for attachment in email.attachments:
        maintype, _, subtype = attachment.mime_type.partition("/")
        message.add_attachment(
            base64.b64decode(attachment.content_base64),
            maintype=maintype,
            subtype=subtype or "octet-stream",
            filename=attachment.filename,
        )
    return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")


def _google_error(resp: httpx.Response) -> tuple[str | None, str | None]:
    """(reason, message) del cuerpo de error de Google; nunca contiene datos del correo."""
    try:
        error = resp.json().get("error", {})
    except (ValueError, AttributeError):
        return None, None
    if not isinstance(error, dict):
        return None, None
    errors = error.get("errors")
    reason = errors[0].get("reason") if isinstance(errors, list) and errors else error.get("status")
    message = error.get("message")
    return reason, message[:200] if isinstance(message, str) else None


class GmailApiGateway:
    """`EmailGateway` sobre la Gmail API (`docs/specs/07-gmail.md`): una llamada por acción."""

    def __init__(
        self,
        *,
        credentials: GoogleCredentialsStore,
        timeout_s: float = 30,
        max_retries: int = 2,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        base_url: str = API_BASE,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._credentials = credentials
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._sleep = sleep
        self._base_url = base_url
        self._transport = transport  # solo para pruebas

    # --- EmailGateway ----------------------------------------------------------------------

    async def capabilities(self, user_id: UUID) -> GatewayCapabilities:
        return GatewayCapabilities(
            can_create_draft=True,
            can_send=True,
            draft_supports_attachments=True,
            send_supports_attachments=True,
        )

    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult:
        raw = await asyncio.to_thread(build_raw_message, email)
        data = await self._post(user_id, "/drafts", {"message": {"raw": raw}}, idempotent=True)
        draft_id = data.get("id")
        if not isinstance(draft_id, str) or not draft_id:
            raise UpstreamError("Gmail no devolvió el borrador", details={"retryable": False})
        message = data.get("message")
        message_id = message.get("id") if isinstance(message, dict) else None
        return DraftResult(
            draft_id=draft_id,
            view_url=draft_fallback_url(message_id if isinstance(message_id, str) else draft_id),
        )

    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        raw = await asyncio.to_thread(build_raw_message, email)
        data = await self._post(user_id, "/messages/send", {"raw": raw}, idempotent=False)
        message_id = data.get("id")
        if not isinstance(message_id, str) or not message_id:
            raise UpstreamError(
                "Gmail respondió sin confirmar el envío; revisa tu carpeta de enviados",
                details={"retryable": False},
            )
        thread_id = data.get("threadId")
        return SentResult(
            message_id=message_id, thread_id=thread_id if isinstance(thread_id, str) else None
        )

    # --- internals -------------------------------------------------------------------------

    async def _post(
        self, user_id: UUID, path: str, payload: dict[str, Any], *, idempotent: bool
    ) -> dict[str, Any]:
        """POST autenticado. Con `idempotent=False` (envío) no se reintenta si pudo llegar."""
        token = await self._credentials.get_access_token(user_id)
        headers = {"Authorization": f"Bearer {token}"}
        attempt = 0
        while True:
            cause: Exception | None = None
            try:
                async with (
                    asyncio.timeout(self._timeout_s),
                    httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as http,
                ):
                    resp = await http.post(self._base_url + path, headers=headers, json=payload)
            except (httpx.TransportError, TimeoutError) as exc:
                cause = exc
                error, safe_to_retry = self._transport_error(exc, idempotent=idempotent)
            else:
                if resp.is_success:
                    body = resp.json()
                    return body if isinstance(body, dict) else {}
                error, safe_to_retry = self._status_error(resp, idempotent=idempotent)

            if isinstance(error, GoogleTokenRejected):
                raise error
            if safe_to_retry and attempt < self._max_retries:
                attempt += 1
                logger.warning("gmail api: reintento", extra={"path": path, "attempt": attempt})
                await self._sleep(0.5 * 2 ** (attempt - 1))
                continue
            raise error from cause

    @staticmethod
    def _transport_error(exc: Exception, *, idempotent: bool) -> tuple[UpstreamError, bool]:
        """(error de dominio, ¿es seguro reintentar porque la petición no llegó al servidor?)."""
        if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
            return (
                UpstreamError("No se pudo conectar con Gmail", details={"retryable": True}),
                True,
            )
        logger.warning("gmail api: error de red", extra={"error_type": type(exc).__name__})
        if idempotent:
            return UpstreamError("Gmail no está disponible", details={"retryable": True}), True
        # ¿llegó? No lo sabemos: no se marca reintentable para evitar un doble envío
        return UpstreamError(_AMBIGUOUS_MESSAGE, details={"retryable": False}), False

    @staticmethod
    def _status_error(
        resp: httpx.Response, *, idempotent: bool
    ) -> tuple[GoogleTokenRejected | UpstreamError, bool]:
        status = resp.status_code
        if status == 401:
            return GoogleTokenRejected(), False
        if status == 429:  # rechazado antes de procesarse: reintentar es seguro
            return (
                UpstreamError(
                    "Gmail está limitando las solicitudes; inténtalo en unos segundos",
                    details={"retryable": True},
                ),
                True,
            )
        if status >= 500:
            logger.warning("gmail api: error del servidor", extra={"status": status})
            if idempotent:
                return UpstreamError("Gmail no está disponible", details={"retryable": True}), True
            return UpstreamError(_AMBIGUOUS_MESSAGE, details={"retryable": False}), False
        reason, message = _google_error(resp)
        logger.warning(
            "gmail api: solicitud rechazada",
            extra={"status": status, "reason": reason, "google_message": message},
        )
        text = (
            "Google denegó el permiso para esta acción de Gmail"
            if status == 403
            else "Gmail rechazó la solicitud"
        )
        return UpstreamError(text, details={"retryable": False}), False
