"""`MailboxGateway` sobre el MCP oficial de Gmail (JSON-RPC `tools/call` por HTTP con httpx).

Se escribe a mano porque el SDK de Python de MCP no soporta el protocolo sin sesión del servidor
(`docs/specs/07-gmail.md`). Los nombres de herramienta son configurables y los argumentos y la
forma de las respuestas se interpretan de forma defensiva: confirmar contra `tools/list` del
servidor real (spike pendiente, ver el plan).
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx

from autoapplier.application.ports.email_gateway import GoogleCredentialsStore
from autoapplier.domain.entities.email import EmailSummary, OutgoingEmail, SentResult
from autoapplier.domain.errors import GoogleTokenRejected, UpstreamError

logger = logging.getLogger(__name__)

_AMBIGUOUS_MESSAGE = "No se pudo confirmar la respuesta de Gmail; revisa tu carpeta de enviados"
_ACCEPT = "application/json, text/event-stream"


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _parse_body(resp: httpx.Response) -> dict[str, Any]:
    """Cuerpo JSON-RPC, tanto si el servidor responde JSON como SSE (`data: {...}`)."""
    content_type = resp.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        for line in reversed(resp.text.splitlines()):
            if line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    continue
                return data if isinstance(data, dict) else {}
        return {}
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _tool_payload(result: dict[str, Any]) -> Any:
    """Datos de un `tools/call`: `structuredContent` o el JSON dentro de `content[].text`."""
    if (structured := result.get("structuredContent")) is not None:
        return structured
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                return json.loads(_text(block.get("text")))
            except ValueError:
                continue
    return None


def _header(headers: Any, name: str) -> str:
    if isinstance(headers, list):
        for header in headers:
            if isinstance(header, dict) and _text(header.get("name")).lower() == name:
                return _text(header.get("value"))
    return ""


def _summary(raw: dict[str, Any], thread_id: str | None = None) -> EmailSummary | None:
    """Un correo (o el último mensaje de un hilo) → `EmailSummary`, sin el cuerpo."""
    message = raw
    if isinstance(raw.get("messages"), list) and raw["messages"]:
        message = raw["messages"][-1] if isinstance(raw["messages"][-1], dict) else raw
    message_id = _text(message.get("id")) or _text(raw.get("id"))
    if not message_id:
        return None
    headers = (message.get("payload") or {}).get("headers") if "payload" in message else None
    return EmailSummary(
        id=message_id,
        thread_id=_text(message.get("threadId")) or thread_id or _text(raw.get("threadId")) or None,
        sender=_text(message.get("from")) or _header(headers, "from"),
        subject=_text(message.get("subject")) or _header(headers, "subject"),
        date=_text(message.get("date")) or _header(headers, "date"),
        snippet=(_text(message.get("snippet")) or _text(raw.get("snippet")))[:300],
    )


class GmailMcpGateway:
    """Listar y enviar correos por el MCP de Gmail con el access token OAuth del usuario."""

    def __init__(
        self,
        *,
        credentials: GoogleCredentialsStore,
        url: str,
        list_tool: str = "search_threads",
        send_tool: str = "send_message",
        timeout_s: float = 30,
        max_retries: int = 2,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._credentials = credentials
        self._url = url
        self._list_tool = list_tool
        self._send_tool = send_tool
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._sleep = sleep
        self._transport = transport  # solo para pruebas
        self._request_id = 0

    # --- MailboxGateway --------------------------------------------------------------------

    async def list_emails(
        self, user_id: UUID, *, query: str, max_results: int
    ) -> list[EmailSummary]:
        arguments: dict[str, Any] = {"pageSize": max_results}
        if query:
            arguments["query"] = query
        result = await self._call_tool(user_id, self._list_tool, arguments, idempotent=True)
        payload = _tool_payload(result)
        if isinstance(payload, dict):
            items = payload.get("threads") or payload.get("messages") or []
        else:
            items = payload if isinstance(payload, list) else []
        summaries = [s for item in items if isinstance(item, dict) and (s := _summary(item))]
        return summaries[:max_results]

    async def send_email(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        arguments: dict[str, Any] = {
            "to": email.to,
            "subject": email.subject,
            "body": email.body,
        }
        if email.cc:
            arguments["cc"] = email.cc
        if email.attachments:
            arguments["attachments"] = [
                {
                    "filename": a.filename,
                    "mimeType": a.mime_type,
                    "contentBase64": a.content_base64,
                }
                for a in email.attachments
            ]
        result = await self._call_tool(user_id, self._send_tool, arguments, idempotent=False)
        payload = _tool_payload(result)
        data = payload if isinstance(payload, dict) else {}
        message_id = _text(data.get("id")) or _text(data.get("messageId"))
        if not message_id:
            raise UpstreamError(
                "Gmail respondió sin confirmar el envío; revisa tu carpeta de enviados",
                details={"retryable": False},
            )
        return SentResult(message_id=message_id, thread_id=_text(data.get("threadId")) or None)

    # --- internals -------------------------------------------------------------------------

    async def _call_tool(
        self, user_id: UUID, name: str, arguments: dict[str, Any], *, idempotent: bool
    ) -> dict[str, Any]:
        """`tools/call`. Con `idempotent=False` (envío) no se reintenta si pudo llegar."""
        token = await self._credentials.get_access_token(user_id)
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": _ACCEPT,
        }
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        attempt = 0
        while True:
            cause: Exception | None = None
            try:
                async with (
                    asyncio.timeout(self._timeout_s),
                    httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as http,
                ):
                    resp = await http.post(self._url, headers=headers, json=payload)
            except (httpx.TransportError, TimeoutError) as exc:
                cause = exc
                error, safe_to_retry = self._transport_error(exc, idempotent=idempotent)
            else:
                if resp.is_success:
                    return self._unwrap(resp, name)
                error, safe_to_retry = self._status_error(resp, idempotent=idempotent)

            if isinstance(error, GoogleTokenRejected):
                raise error
            if safe_to_retry and attempt < self._max_retries:
                attempt += 1
                logger.warning("gmail mcp: reintento", extra={"tool": name, "attempt": attempt})
                await self._sleep(0.5 * 2 ** (attempt - 1))
                continue
            raise error from cause

    @staticmethod
    def _unwrap(resp: httpx.Response, tool: str) -> dict[str, Any]:
        body = _parse_body(resp)
        if error := body.get("error"):
            code = error.get("code") if isinstance(error, dict) else None
            logger.warning("gmail mcp: error JSON-RPC", extra={"tool": tool, "rpc_code": code})
            raise UpstreamError("Gmail rechazó la solicitud", details={"retryable": False})
        result = body.get("result")
        if not isinstance(result, dict):
            raise UpstreamError(
                "Gmail devolvió una respuesta inesperada", details={"retryable": False}
            )
        if result.get("isError"):
            logger.warning("gmail mcp: la herramienta falló", extra={"tool": tool})
            raise UpstreamError("Gmail rechazó la solicitud", details={"retryable": False})
        # `input_required` (confirmación propia del servidor) no se responde en nombre del
        # usuario: se informa y no se envía nada. Forma exacta pendiente del spike.
        if result.get("resultType") == "input_required" or result.get("status") == "input_required":
            raise UpstreamError(
                "Gmail pide una confirmación adicional que Autoapplier aún no admite",
                details={"retryable": False},
            )
        return result

    @staticmethod
    def _transport_error(exc: Exception, *, idempotent: bool) -> tuple[UpstreamError, bool]:
        if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
            return (
                UpstreamError("No se pudo conectar con Gmail", details={"retryable": True}),
                True,
            )
        logger.warning("gmail mcp: error de red", extra={"error_type": type(exc).__name__})
        if idempotent:
            return UpstreamError("Gmail no está disponible", details={"retryable": True}), True
        return UpstreamError(_AMBIGUOUS_MESSAGE, details={"retryable": False}), False

    @staticmethod
    def _status_error(
        resp: httpx.Response, *, idempotent: bool
    ) -> tuple[GoogleTokenRejected | UpstreamError, bool]:
        status = resp.status_code
        if status == 401:
            return GoogleTokenRejected(), False
        if status == 429:
            return (
                UpstreamError(
                    "Gmail está limitando las solicitudes; inténtalo en unos segundos",
                    details={"retryable": True},
                ),
                True,
            )
        if status >= 500:
            logger.warning("gmail mcp: error del servidor", extra={"status": status})
            if idempotent:
                return UpstreamError("Gmail no está disponible", details={"retryable": True}), True
            return UpstreamError(_AMBIGUOUS_MESSAGE, details={"retryable": False}), False
        logger.warning("gmail mcp: solicitud rechazada", extra={"status": status})
        text = (
            "Google denegó el permiso para esta acción de Gmail"
            if status == 403
            else "Gmail rechazó la solicitud"
        )
        return UpstreamError(text, details={"retryable": False}), False
