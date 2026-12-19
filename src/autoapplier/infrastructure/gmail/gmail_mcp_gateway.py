"""`MailboxGateway` sobre el MCP oficial de Gmail (JSON-RPC `tools/call` por HTTP con httpx).

Se escribe a mano porque el SDK de Python de MCP no soporta el protocolo sin sesión del servidor
(`docs/specs/07-gmail.md`). Los nombres de herramienta son configurables y los argumentos y la
forma de las respuestas se interpretan de forma defensiva: confirmar contra `tools/list` del
servidor real (spike pendiente, ver el plan).
"""

import asyncio
import base64
import json
import logging
import re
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


_EMAIL_RE = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_MAX_REASON_CHARS = 200
_MISSING_CAPABILITY_CODE = -32021
_MISSING_CAPABILITY_TEXT = "Gmail exige una confirmación propia que este cliente no soporta"
# Claves `params._meta` del protocolo sin sesión de Google Workspace: la versión y las capacidades
# viajan en **cada** petición (y la versión debe coincidir con la cabecera `MCP-Protocol-Version`).
_META_VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
_META_CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"
_META_CLIENT_INFO_KEY = "io.modelcontextprotocol/clientInfo"
_CLIENT_INFO = {"name": "autoapplier", "version": "1.0"}
_RPC_METHOD = "tools/call"


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _mask(text: str) -> str:
    """Quita direcciones de email y recorta: el motivo se registra y se muestra al usuario, pero
    nunca debe llevar datos del correo."""
    return _EMAIL_RE.sub("[email]", text).strip()[:_MAX_REASON_CHARS]


def _mcp_name_header(name: str) -> str:
    """Valor de `Mcp-Name`: el nombre tal cual si es ASCII imprimible y sin espacios en los
    extremos; si no (o si imita el centinela), `=?base64?<valor>?=` como exige la especificación."""
    plain = name.isascii() and name.isprintable() and name == name.strip()
    if plain and not (name.startswith("=?base64?") and name.endswith("?=")):
        return name
    return f"=?base64?{base64.b64encode(name.encode()).decode('ascii')}?="


def _needs_input(result: dict[str, Any]) -> bool:
    return result.get("resultType") == "input_required" or result.get("status") == "input_required"


def _error_info(error: Any) -> dict[str, Any]:
    """`{code, status, message}` de un error JSON-RPC, de un error de API de Google (mismo
    formato) o de un resultado `isError` (el texto va en `content[].text`). Todo opcional."""
    if not isinstance(error, dict):
        return {}
    message = _text(error.get("message"))
    if not message:
        for block in error.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                message = _text(block.get("text"))
                break
    data = error.get("data")
    supported = data.get("supported") if isinstance(data, dict) else None
    if message and isinstance(supported, list) and all(isinstance(v, str) for v in supported):
        message = f"{message} (versiones soportadas: {', '.join(supported[:5])})"
    code = error.get("code")
    return {
        "code": code if isinstance(code, int) else None,
        "status": _text(error.get("status")),
        "message": message,
    }


def _rejection(tool: str, http_status: int, info: dict[str, Any]) -> UpstreamError:
    """Error de dominio para una petición rechazada, con el motivo (enmascarado) si lo hay."""
    reason = _mask(info.get("message") or "")
    missing_capability = info.get("code") == _MISSING_CAPABILITY_CODE or (
        "MissingRequiredClientCapability" in f"{info.get('status')} {reason}"
    )
    logger.warning(
        "gmail mcp: solicitud rechazada",
        extra={
            "tool": tool,
            "status": http_status,
            "rpc_code": info.get("code"),
            "rpc_status": info.get("status"),
            "reason": reason,
        },
    )
    if missing_capability:
        message = _MISSING_CAPABILITY_TEXT
    elif http_status == 403 and not reason:
        message = "Google denegó el permiso para esta acción de Gmail"
    elif reason:
        message = f"Gmail rechazó la solicitud: {reason}"
    else:
        message = "Gmail rechazó la solicitud"
    return UpstreamError(message, details={"retryable": False, "reason": reason or None})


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
        protocol_version: str = "",
        timeout_s: float = 30,
        max_retries: int = 2,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._protocol_version = protocol_version.strip()  # vacío = no enviar la cabecera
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
                    "content": a.content_base64,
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
        """`tools/call`. Con `idempotent=False` (envío) no se reintenta si pudo llegar.

        Si el servidor pide su propia aprobación (`input_required`), se responde **una sola vez**
        con «ALLOW_ONCE»: solo se llega aquí tras el «Permitir una vez» del usuario en nuestra
        tarjeta, que es la acción explícita que exige la regla 4. Una segunda petición de
        aprobación se trata como error (sin bucles).
        """
        params: dict[str, Any] = {"name": name, "arguments": arguments}
        result = await self._post_rpc(user_id, params, idempotent=idempotent)
        if not _needs_input(result):
            return result
        followup = dict(params)
        if state := result.get("requestState"):
            followup["requestState"] = state
        followup["inputResponses"] = {
            "approval_choice": {
                "action": "accept",
                "content": {"approval_choice": "ALLOW_ONCE"},
            }
        }
        logger.info("gmail mcp: aprobación propia del servidor", extra={"tool": name})
        result = await self._post_rpc(user_id, followup, idempotent=idempotent)
        if _needs_input(result):
            raise UpstreamError(
                "Gmail volvió a pedir una confirmación propia y no se pudo completar el envío",
                details={"retryable": False},
            )
        return result

    async def _post_rpc(
        self, user_id: UUID, params: dict[str, Any], *, idempotent: bool
    ) -> dict[str, Any]:
        name = params["name"]
        token = await self._credentials.get_access_token(user_id)
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": _ACCEPT,
        }
        if self._protocol_version:
            headers["MCP-Protocol-Version"] = self._protocol_version
        # Las cabeceras estándar deben reflejar el cuerpo (`method` y `params.name`): si faltan o
        # no coinciden el servidor responde 400 «Header mismatch» (-32020).
        headers["Mcp-Method"] = _RPC_METHOD
        headers["Mcp-Name"] = _mcp_name_header(name)
        meta: dict[str, Any] = {
            # sin sesión: el servidor no recuerda capacidades entre peticiones; declarar la
            # elicitación permite que responda `input_required` en vez de bloquear la llamada
            _META_CAPABILITIES_KEY: {"elicitation": {"form": {}}},
            _META_CLIENT_INFO_KEY: _CLIENT_INFO,
        }
        if self._protocol_version:
            meta[_META_VERSION_KEY] = self._protocol_version
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": _RPC_METHOD,
            "params": {**params, "_meta": meta},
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
            raise _rejection(tool, 200, _error_info(error))
        result = body.get("result")
        if not isinstance(result, dict):
            raise UpstreamError(
                "Gmail devolvió una respuesta inesperada", details={"retryable": False}
            )
        if result.get("isError"):
            raise _rejection(tool, 200, _error_info(result))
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
        return _rejection("", status, _error_info(_parse_body(resp).get("error"))), False
