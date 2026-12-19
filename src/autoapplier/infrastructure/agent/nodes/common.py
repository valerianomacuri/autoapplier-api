"""Utilidades compartidas por los nodos."""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage
from langchain_core.prompt_values import PromptValue
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer

from autoapplier.infrastructure.agent.deps import AgentDeps

VISIBLE_NODES = frozenset({"draft_email", "answer_questions", "respond_help"})

# Claves de `configurable` con datos personales. El prefijo `__` impide que LangChain las copie a
# la metadata de las trazas de LangSmith (copia las claves de `configurable` que no lo tengan).
USER_NAME_KEY = "__user_name"
USER_EMAIL_KEY = "__user_email"

STATUS_LABELS = {
    "guardrails": "Revisando tu mensaje…",
    "routing": "Entendiendo tu solicitud…",
    "extracting_job": "Leyendo la oferta…",
    "retrieving": "Buscando en tu CV…",
    "drafting_email": "Redactando el email…",
    "answering": "Preparando las respuestas…",
    "validating": "Validando el resultado…",
    "saving": "Guardando la posición…",
    "listing_emails": "Buscando en tu Gmail…",
    "sending_email": "Enviando el correo…",
}


def emit(event: str, data: dict[str, Any]) -> None:
    """Evento SSE vía `stream_mode="custom"`."""
    get_stream_writer()({"event": event, "data": data})


def status(step: str, label: str | None = None) -> None:
    emit("status", {"step": step, "label": label or STATUS_LABELS[step]})


def configurable(config: RunnableConfig) -> dict[str, Any]:
    return config.get("configurable", {})


def user_id_of(config: RunnableConfig) -> str:
    return configurable(config)["user_id"]


def run_message_id(config: RunnableConfig) -> str:
    return configurable(config)["run_message_id"]


def emit_text(config: RunnableConfig, text: str) -> None:
    """Emite texto como `token` (para mensajes que no salen de un LLM visible)."""
    emit("token", {"messageId": run_message_id(config), "delta": text})


def ai_message(
    deps: AgentDeps,
    config: RunnableConfig,
    content: str,
    artifacts: dict[str, Any] | None = None,
) -> AIMessage:
    """Único mensaje visible del run: su id es el `messageId` de los eventos SSE."""
    kwargs: dict[str, Any] = {"created_at": deps.clock.now().isoformat()}
    if artifacts:
        kwargs["artifacts"] = artifacts
    return AIMessage(content=content, id=run_message_id(config), additional_kwargs=kwargs)


async def render(
    prompt: ChatPromptTemplate,
    deps: AgentDeps,
    config: RunnableConfig,
    context: str,
    **extra: Any,
) -> PromptValue:
    return await prompt.ainvoke(
        {
            "today": deps.clock.now().date().isoformat(),
            "user_name": configurable(config).get(USER_NAME_KEY, ""),
            "context": context,
            **extra,
        }
    )


def job_summary(job: dict[str, Any] | None) -> str:
    """Resumen de la JD extraída (deriva de texto no confiable: va como dato)."""
    if not job:
        return ""
    techs = ", ".join(job.get("technologies") or [])
    return (
        f"Datos extraídos de la oferta → empresa: {job.get('company') or '?'}; "
        f"posición: {job.get('position') or '?'}; tecnologías: {techs or '?'}"
    )


def text_of(message: AnyMessage) -> str:
    """Contenido de texto de un mensaje (los modelos pueden devolver una lista de bloques)."""
    content: str | Sequence[Any] = message.content
    if isinstance(content, str):
        return content
    return "".join(
        block if isinstance(block, str) else block.get("text", "")
        for block in content
        if isinstance(block, str | dict)
    )
