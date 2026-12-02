from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool

from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.nodes.common import (
    job_summary,
    render,
    status,
    user_id_of,
)
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.agent.tools import search_user_knowledge
from autoapplier.infrastructure.llm.prompts import research as research_prompt

DEFAULT_TECH_QUERIES = 5


def merge_knowledge(
    existing: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Dedupe por id (se queda el de mayor score) y orden por score descendente."""
    by_id: dict[str, dict[str, Any]] = {}
    for chunk in [*existing, *new]:
        current = by_id.get(chunk["id"])
        if current is None or chunk["score"] > current["score"]:
            by_id[chunk["id"]] = chunk
    return sorted(by_id.values(), key=lambda c: c["score"], reverse=True)


def default_queries(state: AgentState) -> list[tuple[str, int]]:
    """Consultas de respaldo si el LLM no buscó nada: (consulta, k)."""
    if state.get("intent") == "interview_answers" or (
        state.get("intent") == "revise" and state.get("revise_target") == "answers"
    ):
        return [(q, 3) for q in state.get("questions", [])]
    job = state.get("job") or {}
    queries = [(f"{job.get('position', '')} {job.get('company', '')}".strip(), 5)]
    queries += [(t, 3) for t in (job.get("technologies") or [])[:DEFAULT_TECH_QUERIES]]
    return [(q, k) for q, k in queries if q]


def make_research(deps: AgentDeps, tool: BaseTool):
    llm = deps.llm.chat(temperature=0.0, visible=False, tools=[tool])

    async def research(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("retrieving")
        messages = list(state.get("research_messages") or [])
        if not messages:
            if state.get("questions") and not state.get("job"):
                untrusted = [("questions", "\n".join(f"- {q}" for q in state["questions"]))]
            else:
                jd = state.get("job_description") or ""
                untrusted = [("job_description", jd)]
            context = build_context(untrusted=untrusted, notes=[job_summary(state.get("job"))])
            messages = list(
                (await render(research_prompt.prompt, deps, config, context)).to_messages()
            )
        reply: AIMessage = await llm.ainvoke(messages)
        messages.append(reply)
        update: dict[str, Any] = {"research_messages": messages}
        if not reply.tool_calls and state.get("tool_calls_made", 0) == 0:
            # el LLM no buscó nada: consultas por defecto (posición + tecnologías, o preguntas)
            found: list[dict[str, Any]] = list(state.get("knowledge", []))
            user_id = UUID(user_id_of(config))
            for query, k in default_queries(state):
                found = merge_knowledge(
                    found, await search_user_knowledge(deps, user_id, query, k=k)
                )
            update["knowledge"] = found
        return update

    return research


def make_research_tools(deps: AgentDeps, tool: BaseTool):
    async def research_tools(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        messages = list(state.get("research_messages") or [])
        last = messages[-1]
        made = state.get("tool_calls_made", 0)
        remaining = max(deps.settings.agent_max_tool_calls - made, 0)
        knowledge: list[dict[str, Any]] = list(state.get("knowledge", []))
        for index, call in enumerate(last.tool_calls):
            if index >= remaining or call["name"] != tool.name:
                messages.append(
                    ToolMessage(
                        content="Búsqueda omitida (límite alcanzado o herramienta desconocida).",
                        tool_call_id=call["id"],
                        status="error",
                    )
                )
                continue
            try:
                result = await tool.ainvoke(call, config)
            except Exception as exc:
                messages.append(
                    ToolMessage(
                        content=f"Error en la búsqueda: {exc}",
                        tool_call_id=call["id"],
                        status="error",
                    )
                )
                made += 1
                continue
            messages.append(result)
            knowledge = merge_knowledge(knowledge, result.artifact or [])
            made += 1
        return {"research_messages": messages, "knowledge": knowledge, "tool_calls_made": made}

    return research_tools
