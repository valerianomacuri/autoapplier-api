from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.errors import is_transient
from autoapplier.infrastructure.agent.nodes.extraction import (
    make_extract_job,
    make_parse_questions,
)
from autoapplier.infrastructure.agent.nodes.guardrail import (
    make_input_guardrail,
    make_respond_blocked,
)
from autoapplier.infrastructure.agent.nodes.job import make_confirm_save_job, make_save_job
from autoapplier.infrastructure.agent.nodes.mailbox import (
    make_confirm_send_email,
    make_list_emails,
    make_send_last_draft,
)
from autoapplier.infrastructure.agent.nodes.research import make_research, make_research_tools
from autoapplier.infrastructure.agent.nodes.routing import (
    make_respond_help,
    make_respond_no_job,
    make_route_intent,
)
from autoapplier.infrastructure.agent.nodes.writing import (
    make_answer_questions,
    make_draft_email,
    make_validate_output,
    writes_email,
)
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.agent.tools import make_search_tool
from autoapplier.infrastructure.llm.prompts import (
    answer_question,
    draft_email,
    extract_job,
    grounding_judge,
    help,
    injection_classifier,
    parse_questions,
    research,
    router,
)

PROMPT_VERSIONS = {
    module.__name__.rsplit(".", 1)[-1]: module.PROMPT_VERSION
    for module in (
        router,
        extract_job,
        parse_questions,
        research,
        draft_email,
        answer_question,
        help,
        injection_classifier,
        grounding_judge,
    )
}


def _after_guardrail(state: AgentState) -> str:
    return "route_intent" if (state.get("guardrail") or {}).get("allowed") else "respond_blocked"


def _after_route(state: AgentState) -> str:
    intent = state.get("intent")
    if intent == "save_job":
        # `route_intent` ya eligió la JD: la procesada (se reutiliza), una por extraer o ninguna
        if state.get("job"):
            return "confirm_save_job"
        return "extract_job" if state.get("job_description") else "respond_no_job"
    return {
        "apply_email": "extract_job",
        "interview_answers": "parse_questions",
        "revise": "research",
        "list_emails": "list_emails",
        "send_email": "confirm_send_email",
    }.get(intent or "", "respond_help")


def _after_extract(state: AgentState) -> str:
    if state.get("intent") != "save_job":
        return "research"
    job = state.get("job") or {}
    # sin empresa ni posición no hay nada que guardar: no se abre una tarjeta vacía
    return "confirm_save_job" if job.get("company") or job.get("position") else "respond_no_job"


def _writer(state: AgentState) -> str:
    """`write` es un despachador: draft_email o answer_questions según el intent."""
    return "draft_email" if writes_email(state) else "answer_questions"


def _after_research(state: AgentState, max_calls: int) -> str:
    last = (state.get("research_messages") or [None])[-1]
    wants_tools = isinstance(last, AIMessage) and bool(last.tool_calls)
    if wants_tools and state.get("tool_calls_made", 0) < max_calls:
        return "research_tools"
    return _writer(state)


def _after_validate(state: AgentState) -> str:
    if state.get("validation_feedback"):  # falló y queda un reintento
        return _writer(state)
    if writes_email(state) and state.get("job") and state.get("job_decision") is None:
        return "confirm_save_job"
    return END


def _after_confirm(state: AgentState) -> str:
    return "save_job" if state.get("job_decision") == "approved" else END


def _after_save(state: AgentState) -> str:
    return "confirm_save_job" if state.get("job_decision") is None else END


def _after_confirm_send(state: AgentState) -> str:
    decision = state.get("send_decision")
    if decision == "approved":
        return "send_last_draft"
    return "confirm_send_email" if decision == "stale" else END


def build_graph(
    deps: AgentDeps, checkpointer: BaseCheckpointSaver | None
) -> CompiledStateGraph[AgentState, Any, Any, Any]:
    """Se compila una sola vez (lifespan). Ver el diagrama en `05-agente-langgraph.md`."""
    tool = make_search_tool(deps)
    max_calls = deps.settings.agent_max_tool_calls

    # nodos con LLM/red: se reintentan ante fallos transitorios (timeouts, 429, 5xx)
    retry = RetryPolicy(
        max_attempts=deps.settings.agent_retry_max_attempts,
        initial_interval=deps.settings.agent_retry_initial_interval_s,
        backoff_factor=2.0,
        retry_on=is_transient,
    )

    g = StateGraph(AgentState)
    g.add_node("input_guardrail", make_input_guardrail(deps), retry_policy=retry)
    g.add_node("respond_blocked", make_respond_blocked(deps))
    g.add_node("route_intent", make_route_intent(deps), retry_policy=retry)
    g.add_node("respond_help", make_respond_help(deps), retry_policy=retry)
    g.add_node("respond_no_job", make_respond_no_job(deps))
    g.add_node("extract_job", make_extract_job(deps), retry_policy=retry)
    g.add_node("parse_questions", make_parse_questions(deps), retry_policy=retry)
    g.add_node("research", make_research(deps, tool), retry_policy=retry)
    g.add_node("research_tools", make_research_tools(deps, tool), retry_policy=retry)
    g.add_node("draft_email", make_draft_email(deps), retry_policy=retry)
    g.add_node("answer_questions", make_answer_questions(deps), retry_policy=retry)
    g.add_node("validate_output", make_validate_output(deps), retry_policy=retry)
    g.add_node("confirm_save_job", make_confirm_save_job(deps))
    g.add_node("save_job", make_save_job(deps))
    g.add_node("list_emails", make_list_emails(deps), retry_policy=retry)
    g.add_node("confirm_send_email", make_confirm_send_email(deps))
    # sin RetryPolicy: reintentar un envío que ya llegó a Gmail duplicaría el correo
    g.add_node("send_last_draft", make_send_last_draft(deps))

    g.add_edge(START, "input_guardrail")
    g.add_conditional_edges(
        "input_guardrail", _after_guardrail, ["route_intent", "respond_blocked"]
    )
    g.add_edge("respond_blocked", END)
    g.add_conditional_edges(
        "route_intent",
        _after_route,
        [
            "extract_job",
            "parse_questions",
            "research",
            "confirm_save_job",
            "respond_no_job",
            "respond_help",
            "list_emails",
            "confirm_send_email",
        ],
    )
    g.add_edge("respond_help", END)
    g.add_edge("list_emails", END)
    g.add_conditional_edges(
        "confirm_send_email", _after_confirm_send, ["send_last_draft", "confirm_send_email", END]
    )
    g.add_edge("send_last_draft", END)
    g.add_edge("respond_no_job", END)
    g.add_conditional_edges(
        "extract_job", _after_extract, ["confirm_save_job", "research", "respond_no_job"]
    )
    g.add_edge("parse_questions", "research")
    g.add_conditional_edges(
        "research",
        lambda state: _after_research(state, max_calls),
        ["research_tools", "draft_email", "answer_questions"],
    )
    # con el presupuesto de búsquedas agotado se pasa a redactar sin otra vuelta del LLM
    g.add_conditional_edges(
        "research_tools",
        lambda state: "research" if state.get("tool_calls_made", 0) < max_calls else _writer(state),
        ["research", "draft_email", "answer_questions"],
    )
    g.add_edge("draft_email", "validate_output")
    g.add_edge("answer_questions", "validate_output")
    g.add_conditional_edges(
        "validate_output",
        _after_validate,
        ["draft_email", "answer_questions", "confirm_save_job", END],
    )
    g.add_conditional_edges("confirm_save_job", _after_confirm, ["save_job", END])
    g.add_conditional_edges("save_job", _after_save, ["confirm_save_job", END])
    return g.compile(checkpointer=checkpointer, name="autoapplier-chat")
