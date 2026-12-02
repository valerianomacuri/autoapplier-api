import hashlib
import logging
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, Interrupt

from autoapplier.application.ports.agent import AgentEvent, AgentUser, ChatHistory
from autoapplier.application.ports.auth import Clock
from autoapplier.domain.errors import ConversationBusy, NoPendingInterrupt
from autoapplier.infrastructure.agent.nodes.common import VISIBLE_NODES, text_of

logger = logging.getLogger(__name__)

STREAM_MODES = ["messages", "updates", "custom"]


def interrupt_to_dto(item: Interrupt) -> dict[str, Any]:
    value = item.value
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
    return result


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
                "user_name": user.name,
                "run_message_id": message_id,
            },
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

    async def mark_email_sent(
        self,
        *,
        user: AgentUser,
        conversation_id: UUID,
        message_id: str,
        sent_at: str,
        gmail_message_id: str,
    ) -> bool:
        """Reemplaza el AIMessage (mismo id → reducer `add_messages`) con `artifacts.emailSent`.

        `aupdate_state` crea un checkpoint nuevo: si había un interrupt pendiente (el caso normal,
        el email se genera junto con `confirm_save_job`), su tarea queda por ejecutar y el
        interrupt desaparece del estado. Como `confirm_save_job` es idempotente y de solo lectura,
        se vuelve a ejecutar para re-emitirlo. Su `id` cambia: la UI debe recargar `/messages`
        tras enviar para obtener el vigente.
        """
        config = self._thread(conversation_id)
        async with self._run_lock(conversation_id):
            snapshot = await self._graph.aget_state(config)
            target = next(
                (
                    m
                    for m in (snapshot.values or {}).get("messages", [])
                    if isinstance(m, AIMessage) and m.id == message_id
                ),
                None,
            )
            if target is None:
                return False
            had_interrupt = any(task.interrupts for task in snapshot.tasks)
            kwargs = dict(target.additional_kwargs)
            artifacts = dict(kwargs.get("artifacts") or {})
            artifacts["emailSent"] = {"at": sent_at, "gmailMessageId": gmail_message_id}
            kwargs["artifacts"] = artifacts
            updated = target.model_copy(update={"additional_kwargs": kwargs})
            await self._graph.aupdate_state(config, {"messages": [updated]})
            if had_interrupt:
                await self._drain(None, self._config(user, conversation_id, str(uuid4())))
            return True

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
                elif mode == "updates" and "__interrupt__" in chunk:
                    for item in chunk["__interrupt__"]:
                        yield AgentEvent("interrupt", interrupt_to_dto(item))
        except Exception:
            # el detalle va al log; al cliente solo un mensaje genérico (sin datos internos)
            logger.exception("agent run failed", extra=log_extra)
            yield AgentEvent(
                "error",
                {
                    "code": "AGENT_ERROR",
                    "message": "No pude completar la solicitud. Inténtalo de nuevo.",
                    "retryable": True,
                },
            )
        yield AgentEvent("done", {"messageId": message_id})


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
