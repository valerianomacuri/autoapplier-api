"""Nodos del buzón de Gmail por MCP: listar correos y enviar el último draft.

Listar es de solo lectura. Enviar nunca lo decide el LLM: `confirm_send_email` pausa el grafo con
`interrupt()` y solo un «approve» del usuario, con la huella del contenido que vio, llega a
`send_last_draft`.
"""

from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from autoapplier.application.use_cases.email._prepare import EmailPreparer, validate_email_content
from autoapplier.application.use_cases.email.list_emails import ListEmails
from autoapplier.application.use_cases.email.send_last_draft import (
    LoadLastDraft,
    SendLastDraft,
    content_hash,
)
from autoapplier.domain.errors import DomainError, GmailNotConnected, NoEmailDraft, ValidationError
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.nodes.common import (
    ai_message,
    configurable,
    emit,
    emit_text,
    status,
    user_id_of,
)
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.db.repositories.auth_repositories import SqlUnitOfWork
from autoapplier.infrastructure.db.repositories.idempotency_repository import (
    SqlIdempotencyRepository,
)
from autoapplier.infrastructure.db.repositories.knowledge_repository import (
    SqlKnowledgeDocumentRepository,
)

NO_DRAFT_TEXT = "No hay ningún borrador de email pendiente de enviar en esta conversación."
CANCELLED_TEXT = "Entendido, no envié el correo."
NO_RECIPIENT_TEXT = (
    "El borrador no tiene destinatario. Añádelo en la tarjeta del email "
    "y vuelve a pedirme que lo envíe."
)


def _conversation_id(config: RunnableConfig) -> UUID:
    return UUID(configurable(config)["thread_id"])


def _draft_messages(state: AgentState) -> list[dict[str, Any]]:
    """Mensajes del asistente con sus artifacts, en orden, para resolver «el último draft»."""
    return [
        {"id": m.id, "artifacts": m.additional_kwargs.get("artifacts")}
        for m in state.get("messages", [])
        if isinstance(m, AIMessage) and m.id
    ]


def _connect_artifact(exc: GmailNotConnected) -> dict[str, Any]:
    return {"gmailConnect": {"reason": exc.details.get("reason", "not_connected")}}


def _email_dto(email: Any) -> dict[str, Any]:
    return {
        "id": email.id,
        "threadId": email.thread_id,
        "from": email.sender,
        "subject": email.subject,
        "date": email.date,
        "snippet": email.snippet,
    }


def make_list_emails(deps: AgentDeps):
    async def list_emails(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("listing_emails")
        use_case = ListEmails(mailbox=deps.mailbox, credentials=deps.credentials)
        try:
            emails = await use_case.execute(
                UUID(user_id_of(config)), query=state.get("mail_query") or ""
            )
        except GmailNotConnected as exc:
            text = (
                "Para ver tus correos necesito el permiso de lectura de Gmail: vuelve a conectar "
                "tu cuenta de Google."
                if exc.details.get("reason") == "missing_scope"
                else "Gmail no está conectado: conéctalo para que pueda ver tus correos."
            )
            emit_text(config, text)
            return {"messages": [ai_message(deps, config, text, _connect_artifact(exc))]}
        except DomainError as exc:
            emit_text(config, exc.message)
            return {"messages": [ai_message(deps, config, exc.message)]}

        dtos = [_email_dto(e) for e in emails]
        if dtos:
            emit("emails", {"emails": dtos})
            text = "Estos son tus correos más recientes."
            artifacts: dict[str, Any] | None = {"emails": dtos}
        else:
            text = "No encontré correos que coincidan."
            artifacts = None
        emit_text(config, text)
        return {"messages": [ai_message(deps, config, text, artifacts)]}

    return list_emails


def make_confirm_send_email(deps: AgentDeps):
    loader = LoadLastDraft(artifacts=deps.artifacts)

    async def confirm_send_email(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        user_id = UUID(user_id_of(config))
        try:
            request = await loader.execute(
                user_id, _conversation_id(config), _draft_messages(state)
            )
        except NoEmailDraft:
            emit_text(config, NO_DRAFT_TEXT)
            return {
                "send_decision": "rejected",
                "messages": [ai_message(deps, config, NO_DRAFT_TEXT)],
            }
        # No se pide permiso por algo que no se puede enviar (p. ej. sin destinatario).
        try:
            validate_email_content(request, deps.email_guard)
        except ValidationError as exc:
            text = (
                NO_RECIPIENT_TEXT
                if not request.to
                else f"El borrador no se puede enviar: {exc.message}. "
                "Corrígelo en la tarjeta del email y vuelve a pedirme que lo envíe."
            )
            emit_text(config, text)
            return {"send_decision": "rejected", "messages": [ai_message(deps, config, text)]}
        digest = content_hash(request)
        # Solo lecturas antes del interrupt: el nodo se re-ejecuta al reanudar.
        answer = interrupt(
            {
                "type": "confirm_send_email",
                "messageId": request.message_id,
                "to": request.to,
                "cc": request.cc,
                "subject": request.subject,
                "body": request.body,
                "attachments": [],
                "contentHash": digest,
                "gmailConnected": await deps.credentials.is_connected(user_id),
            }
        )
        if answer.get("decision") != "approve":
            update: dict[str, Any] = {"send_decision": "rejected"}
            if not answer.get("silent"):
                emit_text(config, CANCELLED_TEXT)
                update["messages"] = [ai_message(deps, config, CANCELLED_TEXT)]
            return update
        shown = (answer.get("edits") or {}).get("contentHash")
        if shown != digest:
            # el borrador cambió (o el cliente no dijo qué vio): se vuelve a pedir confirmación
            return {"send_decision": "stale"}
        return {"send_decision": "approved"}

    return confirm_send_email


def make_send_last_draft(deps: AgentDeps):
    loader = LoadLastDraft(artifacts=deps.artifacts)

    async def send_last_draft(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("sending_email")
        user_id = UUID(user_id_of(config))
        try:
            request = await loader.execute(
                user_id, _conversation_id(config), _draft_messages(state)
            )
            async with deps.sessionmaker() as session:
                result = await SendLastDraft(
                    preparer=EmailPreparer(
                        documents=SqlKnowledgeDocumentRepository(session),
                        storage=deps.storage,
                        guard=deps.email_guard,
                    ),
                    mailbox=deps.mailbox,
                    credentials=deps.credentials,
                    idempotency=SqlIdempotencyRepository(session),
                    artifacts=deps.artifacts,
                    clock=deps.clock,
                    uow=SqlUnitOfWork(session),
                ).execute(user_id, request)
        except GmailNotConnected as exc:
            text = "Gmail no está conectado: conéctalo y vuelve a pedirme que envíe el correo."
            emit_text(config, text)
            return {"messages": [ai_message(deps, config, text, _connect_artifact(exc))]}
        except DomainError as exc:
            text = f"No pude enviar el correo: {exc.message}"
            emit_text(config, text)
            return {"messages": [ai_message(deps, config, text)]}

        emit("email_sent", {"messageId": request.message_id, "gmailMessageId": result.message_id})
        text = f"Envié el correo a {', '.join(request.to)} con el asunto «{request.subject}»."
        emit_text(config, text)
        return {"messages": [ai_message(deps, config, text)]}

    return send_last_draft
