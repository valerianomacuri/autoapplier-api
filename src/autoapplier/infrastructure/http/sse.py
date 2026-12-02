import asyncio
import contextlib
import json
from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

from autoapplier.application.ports.agent import AgentEvent

HEARTBEAT_SECONDS = 15.0
PING = ": ping\n\n"


def encode_event(event: AgentEvent) -> str:
    return (
        f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False, default=str)}\n\n"
    )


async def _with_heartbeat(events: AsyncIterator[AgentEvent], interval: float) -> AsyncIterator[str]:
    """Emite `: ping` si pasan `interval` segundos sin eventos (sin cancelar el generador)."""
    pending = asyncio.ensure_future(anext(events))
    try:
        while True:
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield PING
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                return
            yield encode_event(event)
            pending = asyncio.ensure_future(anext(events))
    finally:
        if not pending.done():
            pending.cancel()
        with contextlib.suppress(BaseException):
            await pending


async def sse_response(
    events: AsyncIterator[AgentEvent], *, heartbeat: float = HEARTBEAT_SECONDS
) -> StreamingResponse:
    """Consume el primer evento *antes* de abrir la respuesta: así los errores de arranque
    (409 `CONVERSATION_BUSY`, 409 `NO_PENDING_INTERRUPT`) salen como JSON normal, no como SSE."""
    try:
        first = await anext(events)
    except StopAsyncIteration:
        first = None

    async def body() -> AsyncIterator[str]:
        try:
            if first is not None:
                yield encode_event(first)
            async for chunk in _with_heartbeat(events, heartbeat):
                yield chunk
        finally:
            await events.aclose()  # type: ignore[attr-defined]

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
