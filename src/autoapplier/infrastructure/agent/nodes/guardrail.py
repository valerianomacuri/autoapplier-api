from typing import Any

from langchain_core.runnables import RunnableConfig

from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.guardrails.input import MAX_INPUT_CHARS, run_input_guardrail
from autoapplier.infrastructure.agent.nodes.common import ai_message, emit_text, status
from autoapplier.infrastructure.agent.schemas import InjectionVerdict
from autoapplier.infrastructure.agent.state import AgentState

_BLOCK_MESSAGES = {
    "input_too_long": (
        f"No puedo procesar este mensaje porque es demasiado largo (máximo {MAX_INPUT_CHARS:,} "
        "caracteres). Acórtalo o pega solo la parte relevante."
    ),
    "empty_input": "Tu mensaje está vacío. Pega una oferta o tus preguntas de entrevista.",
    "prompt_injection": (
        "No puedo procesar este mensaje porque parece contener instrucciones dirigidas al "
        "asistente (por ejemplo, ignorar sus reglas o revelar su configuración). Pega solo el "
        "texto de la oferta o tus preguntas, sin esas instrucciones."
    ),
    "moderation_flagged": (
        "No puedo procesar este mensaje porque contiene contenido que incumple las políticas de "
        "uso. Si es una oferta legítima, revisa el texto y vuelve a intentarlo."
    ),
}


def make_input_guardrail(deps: AgentDeps):
    classifier = deps.llm.structured(InjectionVerdict, temperature=0.0)

    async def input_guardrail(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("guardrails")
        result = await run_input_guardrail(
            state.get("user_input", ""),
            deps=deps,
            config=config,
            classifier=classifier,
            moderator=deps.moderator,
        )
        return {
            "guardrail": result.to_state(),
            "user_input": result.sanitized_text,
            # cada run empieza limpio; se conservan job_decision, email_draft e interview_answers
            # para poder ajustar ("revise") sin volver a pedir guardar la JD
            "intent": None,
            "revise_target": None,
            "attempts": 0,
            "validation_feedback": None,
            "validation_warning": None,
            "knowledge": [],
            "research_messages": [],
            "tool_calls_made": 0,
            "saved_job_id": None,
            "job_edits": None,
            "job_error": None,
        }

    return input_guardrail


def make_respond_blocked(deps: AgentDeps):
    async def respond_blocked(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        reasons = (state.get("guardrail") or {}).get("reasons") or []
        text = next(
            (_BLOCK_MESSAGES[r] for r in reasons if r in _BLOCK_MESSAGES),
            "No puedo procesar este mensaje.",
        )
        emit_text(config, text)
        return {"messages": [ai_message(deps, config, text)]}

    return respond_blocked
