from typing import Any

from langchain_core.runnables import RunnableConfig

from autoapplier.infrastructure.agent.context import build_context, format_history
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.nodes.common import ai_message, render, status, text_of
from autoapplier.infrastructure.agent.schemas import RouteDecision
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.llm.prompts import help as help_prompt
from autoapplier.infrastructure.llm.prompts import router as router_prompt

MIN_CONFIDENCE = 0.6


def make_route_intent(deps: AgentDeps):
    router = deps.llm.structured(RouteDecision, temperature=0.0)

    async def route_intent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("routing")
        user_input = state["user_input"]
        context = build_context(
            history=format_history(state.get("messages", [])),
            untrusted=[("user_message", user_input)],
        )
        decision: RouteDecision = await router.ainvoke(
            await render(router_prompt.prompt, deps, config, context)
        )

        intent = decision.intent
        target = decision.revise_target
        if decision.confidence < MIN_CONFIDENCE:
            intent = "out_of_scope"
        if intent == "revise":
            if target is None:
                target = (
                    "email"
                    if state.get("email_draft")
                    else "answers"
                    if state.get("interview_answers")
                    else None
                )
            has_target = (target == "email" and state.get("email_draft")) or (
                target == "answers" and state.get("interview_answers")
            )
            if not has_target:  # nada que ajustar todavía
                intent, target = "out_of_scope", None

        update: dict[str, Any] = {
            "intent": intent,
            "revise_target": target if intent == "revise" else None,
        }
        if intent in ("apply_email", "save_job"):
            # JD nueva: se vuelve a preguntar por guardarla
            update |= {
                "job_description": decision.job_description or user_input,
                "job": None,
                "job_decision": None,
                "email_draft": None,
            }
        elif intent == "interview_answers":
            update |= {
                "questions_raw": decision.questions_raw or user_input,
                "questions": [],
                "interview_answers": [],
            }
        return update

    return route_intent


def make_respond_help(deps: AgentDeps):
    llm = deps.llm.chat(temperature=0.3, visible=True)

    async def respond_help(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        context = build_context(untrusted=[("user_message", state.get("user_input", ""))])
        reply = await llm.ainvoke(await render(help_prompt.prompt, deps, config, context))
        return {"messages": [ai_message(deps, config, text_of(reply).strip())]}

    return respond_help
