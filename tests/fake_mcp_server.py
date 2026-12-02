"""Servidor MCP falso de Gmail (FastMCP, streamable HTTP) para probar el gateway sin red externa."""

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class FakeGmailServer:
    url: str
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    auth_headers: list[str] = field(default_factory=list)
    expected_token: str | None = None  # si se define, otro token → 401
    draft_response: dict[str, Any] = field(
        default_factory=lambda: {"id": "draft-1", "threadId": "thr-1", "viewUrl": "https://view/d1"}
    )
    send_response: dict[str, Any] = field(
        default_factory=lambda: {"id": "msg-1", "threadId": "thr-1"}
    )
    fail_tools: set[str] = field(default_factory=set)

    def calls_to(self, tool: str) -> list[dict[str, Any]]:
        return [args for name, args in self.calls if name == tool]


class _HeaderGate:
    """Registra `Authorization` y responde 401 si el token no es el esperado."""

    def __init__(self, app, state: FakeGmailServer):
        self._app = app
        self._state = state

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            auth = headers.get(b"authorization", b"").decode()
            self._state.auth_headers.append(auth)
            expected = self._state.expected_token
            if expected is not None and auth != f"Bearer {expected}":
                await send(
                    {"type": "http.response.start", "status": 401, "headers": [(b"x-a", b"1")]}
                )
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await self._app(scope, receive, send)


def _build_mcp(state: FakeGmailServer, port: int, *, attachments: bool, send_attachments: bool):
    mcp = FastMCP("fake-gmail", host="127.0.0.1", port=port)

    def record(name: str, args: dict[str, Any]) -> None:
        state.calls.append((name, args))
        if name in state.fail_tools:
            raise ValueError("boom")

    if attachments:

        @mcp.tool()
        def create_draft(
            to: list[str],
            subject: str,
            body: str,
            cc: list[str] | None = None,
            attachments: list[dict[str, str]] | None = None,
        ) -> str:
            record("create_draft", _args(locals()))
            return json.dumps(state.draft_response)
    else:

        @mcp.tool()
        def create_draft(  # type: ignore[no-redef]
            to: list[str], subject: str, body: str, cc: list[str] | None = None
        ) -> str:
            record("create_draft", _args(locals()))
            return json.dumps(state.draft_response)

    if send_attachments:

        @mcp.tool()
        def send_message(
            to: list[str],
            subject: str,
            body: str,
            cc: list[str] | None = None,
            attachments: list[dict[str, str]] | None = None,
        ) -> str:
            record("send_message", _args(locals()))
            return json.dumps(state.send_response)
    else:

        @mcp.tool()
        def send_message(  # type: ignore[no-redef]
            to: list[str], subject: str, body: str, cc: list[str] | None = None
        ) -> str:
            record("send_message", _args(locals()))
            return json.dumps(state.send_response)

    @mcp.tool()
    def list_threads() -> str:  # tool que el gateway no debe exponer
        return "[]"

    return mcp


@asynccontextmanager
async def run_fake_gmail(
    *, attachments: bool = True, send_attachments: bool | None = None
) -> AsyncIterator[FakeGmailServer]:
    port = free_port()
    state = FakeGmailServer(url=f"http://127.0.0.1:{port}/mcp")
    mcp = _build_mcp(
        state,
        port,
        attachments=attachments,
        send_attachments=attachments if send_attachments is None else send_attachments,
    )
    app = _HeaderGate(mcp.streamable_http_app(), state)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.05)
        else:
            raise RuntimeError("el servidor MCP falso no arrancó")
        yield state
    finally:
        server.should_exit = True
        await task


_ARG_NAMES = ("to", "subject", "body", "cc", "attachments")


def _args(local_vars: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in local_vars.items() if k in _ARG_NAMES}
