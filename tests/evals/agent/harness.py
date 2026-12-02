"""Arnés de evals del agente: ejecuta el grafo real y captura nodos, tool calls y estado final."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from evals.seed import EvalUser
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from autoapplier.application.ports.agent import AgentUser
from autoapplier.infrastructure.agent.nodes.common import text_of


@dataclass
class AgentRun:
    conversation_id: UUID
    nodes: list[str] = field(default_factory=list)  # nodos visitados (stream `updates`)
    interrupt: dict[str, Any] | None = None  # payload del interrupt si el run quedó pausado
    state: dict[str, Any] = field(default_factory=dict)  # valores del thread al terminar

    @property
    def intent(self) -> str | None:
        return self.state.get("intent")

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        """Tool calls pedidas por el LLM en `research` (`{name, args}`)."""
        calls: list[dict[str, Any]] = []
        for message in self.state.get("research_messages") or []:
            if isinstance(message, AIMessage):
                calls.extend({"name": c["name"], "args": c["args"]} for c in message.tool_calls)
        return calls

    @property
    def knowledge_texts(self) -> list[str]:
        return [k["content"] for k in self.state.get("knowledge") or []]

    @property
    def email_draft(self) -> dict[str, Any] | None:
        return self.state.get("email_draft")

    @property
    def email_text(self) -> str:
        draft = self.email_draft or {}
        return f"Asunto: {draft.get('subject', '')}\n\n{draft.get('body', '')}".strip()

    @property
    def final_message(self) -> str:
        for message in reversed(self.state.get("messages") or []):
            if isinstance(message, AIMessage):
                return text_of(message)
        return ""


class AgentHarness:
    def __init__(self, app, user: EvalUser):
        self.app = app
        self.user = user
        self._runner = app.state.agent
        self._graph = self._runner._graph  # el grafo compilado, para leer `updates` y el estado

    def _config(self, conversation_id: UUID) -> dict[str, Any]:
        agent_user = AgentUser(id=self.user.id, name=self.user.name, email=self.user.email)
        return self._runner._config(agent_user, conversation_id, str(uuid4()))

    async def _collect(
        self, graph_input: Any, conversation_id: UUID, **stream_kwargs: Any
    ) -> AgentRun:
        run = AgentRun(conversation_id=conversation_id)
        config = self._config(conversation_id)
        async for chunk in self._graph.astream(
            graph_input, config, stream_mode="updates", **stream_kwargs
        ):
            for node, update in chunk.items():
                if node == "__interrupt__":
                    if update:  # con `interrupt_after` llega vacío
                        run.interrupt = update[0].value
                else:
                    run.nodes.append(node)
        snapshot = await self._graph.aget_state(
            {"configurable": {"thread_id": str(conversation_id)}}
        )
        run.state = dict(snapshot.values or {})
        if not run.interrupt:
            pending = [i for task in snapshot.tasks for i in task.interrupts]
            run.interrupt = pending[0].value if pending else None
        return run

    async def send(
        self,
        text: str,
        *,
        conversation_id: UUID | None = None,
        interrupt_after: list[str] | None = None,
    ) -> AgentRun:
        cid = conversation_id or uuid4()
        graph_input = {
            "messages": [
                HumanMessage(
                    content=text,
                    id=str(uuid4()),
                    additional_kwargs={"created_at": self.app.state.clock.now().isoformat()},
                )
            ],
            "user_input": text,
            "user_id": str(self.user.id),
        }
        kwargs = {"interrupt_after": interrupt_after} if interrupt_after else {}
        return await self._collect(graph_input, cid, **kwargs)

    async def resume(
        self,
        run: AgentRun,
        decision: str,
        edits: dict[str, Any] | None = None,
    ) -> AgentRun:
        command = Command(resume={"decision": decision, "edits": edits})
        return await self._collect(command, run.conversation_id)

    async def prime_state(self, conversation_id: UUID, values: dict[str, Any]) -> None:
        """Deja el thread con estado previo (p. ej. un email ya redactado) para probar `revise`."""
        await self._graph.aupdate_state(
            {"configurable": {"thread_id": str(conversation_id)}},
            values,
            as_node="respond_blocked",
        )
