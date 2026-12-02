import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from uuid import UUID

import httpx
from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

from autoapplier.application.ports.email_gateway import GoogleCredentialsStore
from autoapplier.domain.entities.email import (
    DraftResult,
    GatewayCapabilities,
    OutgoingEmail,
    SentResult,
)
from autoapplier.domain.errors import (
    DomainError,
    GoogleTokenRejected,
    UpstreamError,
    ValidationError,
)

logger = logging.getLogger(__name__)

CREATE_DRAFT = "create_draft"
SEND_MESSAGE = "send_message"
USED_TOOLS = (CREATE_DRAFT, SEND_MESSAGE)  # el resto del servidor no se expone

_CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


def _leaves(exc: BaseException) -> Iterator[BaseException]:
    """Aplana ExceptionGroup (anyio/mcp) y cadenas `__cause__` hasta las excepciones reales."""
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            yield from _leaves(inner)
        return
    yield exc
    if exc.__cause__ is not None:
        yield from _leaves(exc.__cause__)


def _schema_properties(tool: BaseTool) -> dict[str, Any]:
    schema = tool.args_schema
    return schema.get("properties", {}) if isinstance(schema, dict) else {}


def _supports(tool: BaseTool | None, field: str) -> bool:
    return tool is not None and field in _schema_properties(tool)


def _capabilities(tools: dict[str, BaseTool]) -> GatewayCapabilities:
    draft, send = tools.get(CREATE_DRAFT), tools.get(SEND_MESSAGE)
    return GatewayCapabilities(
        can_create_draft=draft is not None,
        can_send=send is not None,
        draft_supports_attachments=_supports(draft, "attachments"),
        send_supports_attachments=_supports(send, "attachments"),
    )


def _build_args(tool: BaseTool, email: OutgoingEmail) -> dict[str, Any]:
    """Argumentos según el `inputSchema` real: solo se envían los campos que el tool declara."""
    args: dict[str, Any] = {"to": email.to, "subject": email.subject, "body": email.body}
    if email.cc and _supports(tool, "cc"):
        args["cc"] = email.cc
    if email.attachments:
        args["attachments"] = [
            {"content": a.content_base64, "filename": a.filename, "mimeType": a.mime_type}
            for a in email.attachments
        ]
    return args


def _parse_result(raw: Any) -> dict[str, Any]:
    """El tool devuelve texto JSON (o bloques de contenido con texto JSON)."""
    candidates: list[Any] = []
    if isinstance(raw, list):
        candidates = [b.get("text") if isinstance(b, dict) else b for b in raw]
    else:
        candidates = [raw]
    for item in candidates:
        if isinstance(item, dict):
            return item
        if isinstance(item, str):
            try:
                data = json.loads(item)
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
    return {}


def _pick(data: dict[str, Any], *keys: str) -> str | None:
    """Busca la primera clave presente en el nivel raíz o en `draft` / `message`."""
    for scope in (data, data.get("draft"), data.get("message")):
        if isinstance(scope, dict):
            for key in keys:
                if isinstance(scope.get(key), str) and scope[key]:
                    return scope[key]
    return None


def draft_fallback_url(message_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#drafts?compose={message_id}"


class GmailMcpGateway:
    """`EmailGateway` sobre el servidor MCP remoto de Gmail (`07-mcp-gmail.md`)."""

    def __init__(
        self,
        *,
        url: str,
        credentials: GoogleCredentialsStore,
        timeout_s: float = 30,
        max_retries: int = 2,
        schema_ttl_s: float = 3600,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._url = url
        self._credentials = credentials
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._schema_ttl_s = schema_ttl_s
        self._sleep = sleep
        self._monotonic = monotonic
        self._capabilities: tuple[GatewayCapabilities, float] | None = None

    # --- EmailGateway ----------------------------------------------------------------------

    async def capabilities(self, user_id: UUID) -> GatewayCapabilities:
        cached = self._capabilities
        if cached and self._monotonic() - cached[1] < self._schema_ttl_s:
            return cached[0]
        async with asyncio.timeout(self._timeout_s):
            try:
                await self._load_tools(user_id)
            except DomainError:
                raise
            except Exception as exc:
                raise self._translate(exc, ambiguous=False)[0] from exc
        return self._capabilities[0] if self._capabilities else _capabilities({})

    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult:
        raw = await self._invoke(user_id, CREATE_DRAFT, email, retry_transient=True)
        data = _parse_result(raw)
        draft_id = _pick(data, "id", "draftId")
        if not draft_id:
            raise UpstreamError("Gmail no devolvió el borrador", details={"retryable": False})
        message_id = _pick(data, "messageId") or (
            data["message"]["id"]
            if isinstance(data.get("message"), dict) and data["message"].get("id")
            else draft_id
        )
        view_url = _pick(data, "viewUrl") or draft_fallback_url(message_id)
        return DraftResult(draft_id=draft_id, view_url=view_url)

    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        raw = await self._invoke(user_id, SEND_MESSAGE, email, retry_transient=False)
        data = _parse_result(raw)
        message_id = _pick(data, "id", "messageId")
        if not message_id:
            raise UpstreamError(
                "Gmail respondió sin confirmar el envío; revisa tu carpeta de enviados",
                details={"retryable": False},
            )
        return SentResult(message_id=message_id, thread_id=_pick(data, "threadId"))

    # --- internals -------------------------------------------------------------------------

    async def _load_tools(self, user_id: UUID) -> dict[str, BaseTool]:
        token = await self._credentials.get_access_token(user_id)
        client = MultiServerMCPClient(
            {
                "gmail": {
                    "transport": "streamable_http",
                    "url": self._url,
                    "headers": {"Authorization": f"Bearer {token}"},
                }
            },
            handle_tool_errors=False,  # isError → ToolException (no un mensaje para el modelo)
        )
        tools = {t.name: t for t in await client.get_tools() if t.name in USED_TOOLS}
        self._capabilities = (_capabilities(tools), self._monotonic())
        return tools

    async def _invoke(
        self, user_id: UUID, tool_name: str, email: OutgoingEmail, *, retry_transient: bool
    ) -> Any:
        attempt = 0
        while True:
            sending = False
            try:
                async with asyncio.timeout(self._timeout_s):
                    tools = await self._load_tools(user_id)
                    tool = tools.get(tool_name)
                    if tool is None:
                        raise UpstreamError(
                            "El servidor de Gmail no ofrece esta acción",
                            details={"retryable": False},
                        )
                    if email.attachments and not _supports(tool, "attachments"):
                        raise ValidationError("Esta acción de Gmail no admite adjuntos")
                    sending = True  # a partir de aquí la petición puede haber llegado al servidor
                    return await tool.ainvoke(_build_args(tool, email))
            except DomainError:
                raise
            except Exception as exc:
                error, pre_request = self._translate(exc, ambiguous=sending and not retry_transient)
                if isinstance(error, GoogleTokenRejected):
                    raise error from exc
                retryable = bool(error.details.get("retryable"))
                if (pre_request or (retry_transient and retryable)) and (
                    attempt < self._max_retries
                ):
                    attempt += 1
                    logger.warning(
                        "gmail mcp: reintento", extra={"tool": tool_name, "attempt": attempt}
                    )
                    await self._sleep(0.5 * 2 ** (attempt - 1))
                    continue
                raise error from exc

    def _translate(
        self, exc: Exception, *, ambiguous: bool
    ) -> tuple[GoogleTokenRejected | UpstreamError, bool]:
        """(error de dominio, ¿es seguro reintentar porque la petición no llegó al servidor?)."""
        leaves = list(_leaves(exc))
        for leaf in leaves:
            if isinstance(leaf, httpx.HTTPStatusError) and leaf.response.status_code == 401:
                return GoogleTokenRejected(), False
        if any(isinstance(leaf, _CONNECT_ERRORS) for leaf in leaves):
            return (
                UpstreamError("No se pudo conectar con Gmail", details={"retryable": True}),
                True,
            )
        if any(isinstance(leaf, ToolException) for leaf in leaves):
            return (
                UpstreamError("Gmail rechazó la solicitud", details={"retryable": False}),
                False,
            )
        logger.warning("gmail mcp: error", extra={"error_type": type(exc).__name__})
        if ambiguous:
            # ¿llegó? No lo sabemos: no se marca reintentable para evitar un doble envío
            return (
                UpstreamError(
                    "No se pudo confirmar la respuesta de Gmail; revisa tu carpeta de enviados",
                    details={"retryable": False},
                ),
                False,
            )
        return (
            UpstreamError("Gmail no está disponible", details={"retryable": True}),
            True,
        )
