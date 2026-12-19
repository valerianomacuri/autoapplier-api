import hashlib
import logging
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, Interrupt

from autoapplier.application.ports.agent import AgentEvent, AgentUser, ChatHistory
from autoapplier.application.ports.auth import Clock
from autoapplier.domain.errors import ConversationBusy, NoPendingInterrupt
from autoapplier.infrastructure.agent.errors import classify_error
from autoapplier.infrastructure.agent.nodes.common import (
    USER_EMAIL_KEY,
    USER_NAME_KEY,
    VISIBLE_NODES,
    text_of,
)
from autoapplier.infrastructure.observability.tracing import tag_run

logger = logging.getLogger(__name__)

STREAM_MODES = ["messages", "updates", "custom"]
_UPDATE_AS_NODE = "respond_blocked"  # nodo terminal (→ END): no dispara nodos nuevos


def interrupt_to_dto(item: Interrupt) -> dict[str, Any]:
    value = item.value
    if value["type"] == "confirm_send_email":
        send_keys = (
            "messageId",
            "to",
            "cc",
            "subject",
            "body",
            "attachments",
            "contentHash",
            "gmailConnected",
        )
        return {
            "id": item.id,
            "type": value["type"],
            "payload": {k: value[k] for k in send_keys},
        }
    payload: dict[str, Any] = {"job": value["job"], "duplicateOf": value.get("duplicateOf")}
    if value.get("error"):  # el guardado falló la validación: se muestra al reabrir la tarjeta
        payload["error"] = value["error"]
    return {"id": item.id, "type": value["type"], "payload": payload}


def _to_chat_message(message: HumanMessage | AIMessage) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": message.id,
        "role": "user" if isinstance(message, HumanMessage) else "assistant",
        "content": text_of(message),
        "createdAt": message.additional_kwargs.get("created_at"),
    }
    if artifacts := message.additional_kwargs.get("artifacts"):
        result["artifacts"] = artifacts
    if error := message.additional_kwargs.get("error"):
        result["error"] = error
    return result


def _is_error(message: Any) -> bool:
    return isinstance(message, AIMessage) and bool(message.additional_kwargs.get("error"))


class LangGraphAgentRunner:
    """Ejecuta el grafo y lo traduce al protocolo de eventos SSE de `04-api.md`."""

    def __init__(
        self,
        graph: CompiledStateGraph,
        *,
        clock: Clock,
        recursion_limit: int = 25,
        prompt_versions: dict[str, str] | None = None,
    ):
        self._graph = graph
        self._clock = clock
        self._recursion_limit = recursion_limit
        self._prompt_versions = prompt_versions or {}
        self._active: set[str] = set()  # un solo run activo por conversación

    # --- configuración / estado ------------------------------------------------------------

    def _thread(self, conversation_id: UUID) -> RunnableConfig:
        return {"configurable": {"thread_id": str(conversation_id)}}

    def _config(self, user: AgentUser, conversation_id: UUID, message_id: str) -> RunnableConfig:
        return {
            "configurable": {
                "thread_id": str(conversation_id),
                "user_id": str(user.id),
                USER_NAME_KEY: user.name,  # `__`: no viajan a la metadata de LangSmith
                USER_EMAIL_KEY: user.email,
                "run_message_id": message_id,
            },
            "run_id": uuid4(),  # id de la traza raíz: permite etiquetarla con el intent al final
            "recursion_limit": self._recursion_limit,
            "metadata": {
                "user_id": hashlib.sha256(str(user.id).encode()).hexdigest()[:16],
                "conversation_id": str(conversation_id),
                "prompt_versions": self._prompt_versions,
            },
            "run_name": "autoapplier-chat",
        }

    async def _pending_interrupts(self, conversation_id: UUID) -> list[Interrupt]:
        snapshot = await self._graph.aget_state(self._thread(conversation_id))
        return [i for task in snapshot.tasks for i in task.interrupts]

    # --- API del puerto --------------------------------------------------------------------

    async def stream_message(
        self, *, user: AgentUser, conversation_id: UUID, content: str
    ) -> AsyncIterator[AgentEvent]:
        async with self._run_lock(conversation_id):
            message_id = str(uuid4())
            yield AgentEvent(
                "run_started", {"runId": str(uuid4()), "conversationId": str(conversation_id)}
            )
            await self._discard_failed_run(conversation_id, content)
            if await self._pending_interrupts(conversation_id):
                # mensaje nuevo con interrupt pendiente → se resuelve como `reject` sin streaming
                silent = Command(resume={"decision": "reject", "silent": True})
                await self._drain(silent, self._config(user, conversation_id, str(uuid4())))
            graph_input = {
                "messages": [
                    HumanMessage(
                        content=content,
                        id=str(uuid4()),
                        additional_kwargs={"created_at": self._clock.now().isoformat()},
                    )
                ],
                "user_input": content,
                "user_id": str(user.id),
            }
            config = self._config(user, conversation_id, message_id)
            async for event in self._stream(graph_input, config, message_id, user, conversation_id):
                yield event

    async def stream_resume(
        self,
        *,
        user: AgentUser,
        conversation_id: UUID,
        interrupt_id: str,
        decision: Literal["approve", "reject"],
        edits: dict[str, Any] | None,
    ) -> AsyncIterator[AgentEvent]:
        async with self._run_lock(conversation_id):
            pending = await self._pending_interrupts(conversation_id)
            if not any(i.id == interrupt_id for i in pending):
                raise NoPendingInterrupt()
            message_id = str(uuid4())
            yield AgentEvent(
                "run_started", {"runId": str(uuid4()), "conversationId": str(conversation_id)}
            )
            command = Command(resume={"decision": decision, "edits": edits})
            config = self._config(user, conversation_id, message_id)
            async for event in self._stream(command, config, message_id, user, conversation_id):
                yield event

    async def get_history(self, conversation_id: UUID) -> ChatHistory:
        snapshot = await self._graph.aget_state(self._thread(conversation_id))
        messages = [
            _to_chat_message(m)
            for m in (snapshot.values or {}).get("messages", [])
            if isinstance(m, HumanMessage | AIMessage)
        ]
        interrupts = [i for task in snapshot.tasks for i in task.interrupts]
        pending = interrupt_to_dto(interrupts[0]) if interrupts else None
        return ChatHistory(messages=messages, pending_interrupt=pending)

    async def delete_thread(self, conversation_id: UUID) -> None:
        checkpointer = self._graph.checkpointer
        if checkpointer:  # `False`/None si el grafo se compiló sin checkpointer
            await checkpointer.adelete_thread(str(conversation_id))

    # --- internals -------------------------------------------------------------------------

    def _run_lock(self, conversation_id: UUID) -> "_RunLock":
        return _RunLock(self._active, str(conversation_id))

    async def _drain(self, graph_input: Any, config: RunnableConfig) -> None:
        async for _ in self._graph.astream(graph_input, config, stream_mode="updates"):
            pass

    async def _stream(
        self,
        graph_input: Any,
        config: RunnableConfig,
        message_id: str,
        user: AgentUser,
        conversation_id: UUID,
    ) -> AsyncIterator[AgentEvent]:
        log_extra = {"user_id": str(user.id), "conversation_id": str(conversation_id)}
        intent: str | None = None
        try:
            async for mode, chunk in self._graph.astream(
                graph_input, config, stream_mode=STREAM_MODES
            ):
                if mode == "messages":
                    message, meta = chunk
                    is_visible = meta.get("langgraph_node") in VISIBLE_NODES and "visible" in (
                        meta.get("tags") or []
                    )
                    delta = text_of(message) if is_visible else ""
                    if delta:
                        yield AgentEvent("token", {"messageId": message_id, "delta": delta})
                elif mode == "custom":
                    yield AgentEvent(chunk["event"], chunk["data"])
                elif mode == "updates":
                    routed = chunk.get("route_intent")
                    if isinstance(routed, dict) and routed.get("intent"):
                        intent = routed["intent"]
                    for item in chunk.get("__interrupt__", ()):
                        yield AgentEvent("interrupt", interrupt_to_dto(item))
        except Exception as exc:
            # el detalle va al log; al cliente solo un mensaje genérico (sin datos internos)
            logger.exception("agent run failed", extra=log_extra)
            code, message, retryable = classify_error(exc)
            await self._persist_error(conversation_id, code, message, retryable)
            yield AgentEvent("error", {"code": code, "message": message, "retryable": retryable})
        if (
            intent
        ):  # la traza raíz ya está cerrada; se etiqueta con el intent decidido por el router
            tag_run(config["run_id"], [f"intent:{intent}"])
        yield AgentEvent("done", {"messageId": message_id})

    async def _persist_error(
        self, conversation_id: UUID, code: str, message: str, retryable: bool
    ) -> None:
        """Añade un `AIMessage` de error al thread: el historial queda coherente y es la marca
        con la que «Reintentar» sabe qué reemplazar."""
        error = AIMessage(
            content=message,
            id=str(uuid4()),  # distinto del `messageId` del run: no pisa un mensaje ya entregado
            additional_kwargs={
                "created_at": self._clock.now().isoformat(),
                "error": {"code": code, "retryable": retryable},
            },
        )
        try:
            await self._update_thread(conversation_id, [error])
        except Exception:
            logger.exception("could not persist the error message")

    async def _update_thread(self, conversation_id: UUID, messages: list[Any]) -> None:
        # `as_node` evita la ambigüedad de «qué nodo escribió esto» con nodos pendientes; los
        # nodos pendientes del run fallido se descartan al llegar un input nuevo
        await self._graph.aupdate_state(
            self._thread(conversation_id), {"messages": messages}, as_node=_UPDATE_AS_NODE
        )

    async def _discard_failed_run(self, conversation_id: UUID, content: str) -> None:
        """Contrato de «Reintentar»: el último mensaje del usuario se reenvía con el mismo
        contenido y el último mensaje del thread es un error → el error se reemplaza (y el
        mensaje del usuario que lo provocó también, el run lo vuelve a añadir). Si el usuario
        escribe algo distinto, el error se queda en el historial."""
        snapshot = await self._graph.aget_state(self._thread(conversation_id))
        history = (snapshot.values or {}).get("messages", [])
        if not history or not _is_error(history[-1]):
            return
        last_human = next((m for m in reversed(history) if isinstance(m, HumanMessage)), None)
        if last_human is None or text_of(last_human).strip() != content.strip():
            return
        removals = [RemoveMessage(id=history[-1].id)]
        if len(history) >= 2 and history[-2] is last_human:
            removals.append(RemoveMessage(id=last_human.id))
        await self._update_thread(conversation_id, removals)


class _RunLock:
    """Lock en memoria por conversación; falla rápido con 409 `CONVERSATION_BUSY`."""

    def __init__(self, active: set[str], key: str):
        self._active = active
        self._key = key

    async def __aenter__(self) -> None:
        if self._key in self._active:
            raise ConversationBusy()
        self._active.add(self._key)

    async def __aexit__(self, *exc_info: object) -> None:
        self._active.discard(self._key)
