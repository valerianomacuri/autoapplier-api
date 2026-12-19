from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """Estado del thread. Todo lo que no son mensajes se guarda como dicts JSON-friendly para
    que el checkpointer (msgpack) los serialice sin registrar tipos propios.

    - `job`: `{company, position, technologies, modality, location, seniority, salary,
      contact_email, url, raw_description}` en snake_case (`salary`: `{min, max, currency,
      period, raw}`).
    - `knowledge`: `[{id, content, source, kind, score}]`.
    - `email_draft`: `{to, subject, body, job_preview}` (+ `raw_text`).
    - `interview_answers`: `[{question, answer}]`.
    """

    messages: Annotated[list[AnyMessage], add_messages]  # historial visible del thread
    user_id: str
    intent: (
        Literal[
            "apply_email",
            "interview_answers",
            "save_job",
            "revise",
            "list_emails",
            "send_email",
            "out_of_scope",
        ]
        | None
    )
    revise_target: Literal["email", "answers"] | None
    mail_query: str | None  # consulta de Gmail para `list_emails` (la deduce el router)
    # resultado de la confirmación de envío: `stale` = el borrador cambió mientras se confirmaba
    send_decision: Literal["approved", "rejected", "stale"] | None
    user_input: str  # último mensaje del usuario, ya sanitizado
    job_description: str | None  # texto de la JD (no confiable)
    job: dict[str, Any] | None
    questions_raw: str | None  # texto con las preguntas (lo consume parse_questions)
    questions: list[str]
    knowledge: list[dict[str, Any]]
    email_draft: dict[str, Any] | None
    interview_answers: list[dict[str, str]]
    validation_feedback: str | None  # feedback del validador para el reintento
    attempts: int  # reintentos de redacción (máx. 1)
    guardrail: dict[str, Any] | None
    saved_job_id: str | None
    job_decision: Literal["approved", "rejected"] | None  # evita volver a preguntar en "revise"
    job_edits: dict[str, Any] | None  # ediciones del usuario al aprobar
    job_error: str | None  # error de validación al guardar (se muestra al reabrir el interrupt)
    # trabajo interno de `research` (no forma parte del historial visible)
    research_messages: list[AnyMessage]
    tool_calls_made: int
    # nota de advertencia si la validación falló dos veces
    validation_warning: str | None
