from typing import Any

from langchain_core.runnables import RunnableConfig

from autoapplier.infrastructure.agent.context import (
    build_context,
    format_history,
    format_recent_messages,
    recent_user_message,
)
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.nodes.common import (
    ai_message,
    emit_text,
    render,
    status,
    text_of,
)
from autoapplier.infrastructure.agent.schemas import RouteDecision
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.llm.prompts import help as help_prompt
from autoapplier.infrastructure.llm.prompts import router as router_prompt

MIN_CONFIDENCE = 0.6
NO_JOB_TEXT = "No encuentro ninguna job description en esta conversación. Pégala y la guardo."


def _new_job_update(job_description: str) -> dict[str, Any]:
    return {
        "job_description": job_description,
        "job": None,
        "job_decision": None,
        "email_draft": None,
    }


def _existing_job_update(state: AgentState, ref: int | None) -> dict[str, Any]:
    """Última JD de la conversación para un `save_job` sin oferta en el mensaje.

    Orden: la JD ya procesada en el estado (se reutiliza sin volver a extraer) → la que el router
    señala entre los últimos mensajes → ninguna (`_after_route` responde `respond_no_job`).
    `email_draft` se conserva para que «hazlo más corto» siga funcionando.
    """
    if state.get("job") or state.get("job_description"):
        return {"job_decision": None}
    found = recent_user_message(state.get("messages", []), ref)
    if found:
        return _new_job_update(found) | {"email_draft": state.get("email_draft")}
    return {"job_decision": None}


def make_route_intent(deps: AgentDeps):
    router = deps.llm.structured(RouteDecision, temperature=0.0)

    async def route_intent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("routing")
        user_input = state["user_input"]
        messages = state.get("messages", [])
        context = build_context(
            history=format_history(messages),
            untrusted=[("user_message", user_input)],
            notes=[format_recent_messages(messages)],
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
            "mail_query": (decision.mail_query or "") if intent == "list_emails" else None,
        }
        if intent == "send_email":
            update["send_decision"] = None  # nueva petición de envío: se vuelve a confirmar
        if intent == "apply_email" or (intent == "save_job" and decision.message_contains_job):
            # JD nueva: manda la última y se vuelve a preguntar por guardarla
            update |= _new_job_update(decision.job_description or user_input)
        elif intent == "save_job":
            # «guárdala»: la JD no viene en el mensaje, se busca la última de la conversación
            update |= _existing_job_update(state, decision.job_description_ref)
        elif intent == "interview_answers":
            update |= {
                "questions_raw": decision.questions_raw or user_input,
                "questions": [],
                "interview_answers": [],
            }
        return update

    return route_intent


def make_respond_no_job(deps: AgentDeps):
    """Plantilla fija (sin LLM): pidieron guardar una oferta y no hay ninguna que guardar."""

    async def respond_no_job(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        emit_text(config, NO_JOB_TEXT)
        return {"messages": [ai_message(deps, config, NO_JOB_TEXT)]}

    return respond_no_job


def make_respond_help(deps: AgentDeps):
    llm = deps.llm.chat(temperature=0.3, visible=True)

    async def respond_help(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        context = build_context(untrusted=[("user_message", state.get("user_input", ""))])
        reply = await llm.ainvoke(await render(help_prompt.prompt, deps, config, context))
        return {"messages": [ai_message(deps, config, text_of(reply).strip())]}

    return respond_help
