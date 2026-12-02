from typing import Any

from langchain_core.runnables import RunnableConfig

from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.errors import LlmOutputInvalid
from autoapplier.infrastructure.agent.guardrails.groundedness import find_unsupported
from autoapplier.infrastructure.agent.guardrails.output import (
    check_answers,
    check_email,
    parse_email,
)
from autoapplier.infrastructure.agent.nodes.common import (
    USER_EMAIL_KEY,
    ai_message,
    configurable,
    emit,
    emit_text,
    job_summary,
    render,
    status,
    text_of,
)
from autoapplier.infrastructure.agent.schemas import GroundingVerdict
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.llm.prompts import answer_question as answer_prompt
from autoapplier.infrastructure.llm.prompts import draft_email as draft_prompt

# B5: los adjuntos llegan con el envío (B6); el borrador nunca menciona un CV adjunto.
HAS_ATTACHMENT = False


def writes_email(state: AgentState) -> bool:
    intent = state.get("intent")
    return intent == "apply_email" or (intent == "revise" and state.get("revise_target") == "email")


def _answers_markdown(answers: list[dict[str, str]]) -> str:
    return "\n\n".join(f"### {a['question']}\n\n{a['answer']}" for a in answers)


def make_draft_email(deps: AgentDeps):
    async def draft_email(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("drafting_email")
        # intento 0: tokens visibles; el reintento es interno (el resultado llega en `email_draft`)
        llm = deps.llm.chat(temperature=0.4, visible=state.get("attempts", 0) == 0)
        job = state.get("job") or {}
        untrusted = [("job_description", state.get("job_description") or "")]
        notes = [job_summary(job)]
        if state.get("intent") == "revise":
            previous = (state.get("email_draft") or {}).get("raw_text", "")
            untrusted.append(("previous_email", previous))
            notes.append(f"Instrucción de ajuste del usuario: {state.get('user_input', '')}")
        context = build_context(
            knowledge=state.get("knowledge", []),
            untrusted=untrusted,
            notes=notes,
            feedback=state.get("validation_feedback"),
        )
        reply = await llm.ainvoke(
            await render(
                draft_prompt.prompt,
                deps,
                config,
                context,
                has_attachment=str(HAS_ATTACHMENT).lower(),
            )
        )
        raw = text_of(reply).strip()
        parsed = parse_email(raw)
        subject, body = parsed if parsed else ("", raw)
        contact = job.get("contact_email")
        preview = (
            {"company": job.get("company", ""), "position": job.get("position", "")}
            if job
            else None
        )
        return {
            "email_draft": {
                "to": [contact] if contact else [],
                "subject": subject,
                "body": body,
                "jobPreview": preview,
                "raw_text": raw,
            }
        }

    return draft_email


def make_answer_questions(deps: AgentDeps):
    async def answer_questions(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("answering")
        visible = state.get("attempts", 0) == 0
        llm = deps.llm.chat(temperature=0.4, visible=visible)
        previous = {a["question"]: a["answer"] for a in state.get("interview_answers", [])}
        revising = state.get("intent") == "revise"
        answers: list[dict[str, str]] = []
        for question in state.get("questions", []):
            if visible:
                emit_text(config, f"### {question}\n\n")
            untrusted = [("questions", question)]
            notes: list[str] = []
            if revising and question in previous:
                untrusted.append(("previous_answers", previous[question]))
                notes.append(f"Instrucción de ajuste del usuario: {state.get('user_input', '')}")
            context = build_context(
                knowledge=state.get("knowledge", []),
                untrusted=untrusted,
                notes=notes,
                feedback=state.get("validation_feedback"),
            )
            reply = await llm.ainvoke(await render(answer_prompt.prompt, deps, config, context))
            answers.append({"question": question, "answer": text_of(reply).strip()})
            if visible:
                emit_text(config, "\n\n")
        return {"interview_answers": answers}

    return answer_questions


def _quoted(phrases: list[str]) -> str:
    return "; ".join(f"«{p}»" for p in phrases)


def make_validate_output(deps: AgentDeps):
    judge = deps.llm.structured(GroundingVerdict, temperature=0.0)

    async def validate_output(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("validating")
        email = writes_email(state)
        draft = state.get("email_draft") or {}
        answers = state.get("interview_answers", [])
        job = state.get("job") or {}
        allowed_emails = [configurable(config).get(USER_EMAIL_KEY, ""), job.get("contact_email")]
        problems = (
            check_email(
                draft.get("subject", ""),
                draft.get("body", ""),
                company=job.get("company"),
                position=job.get("position"),
                allowed_emails=allowed_emails,
            )
            if email
            else check_answers(answers, state.get("questions", []), allowed_emails=allowed_emails)
        )
        attempts = state.get("attempts", 0)
        if email and not draft.get("subject") and attempts >= 1:
            # el reintento con feedback tampoco produjo «Asunto: …» + cuerpo
            raise LlmOutputInvalid("email sin el formato Asunto/cuerpo tras el reintento")

        # groundedness (el check más caro: solo si el resto pasó)
        unsupported: list[str] = []
        if not problems:
            text = (
                f"{draft.get('subject', '')}\n\n{draft.get('body', '')}"
                if email
                else "\n\n".join(a["answer"] for a in answers)
            )
            unsupported = await find_unsupported(
                judge, deps, config, knowledge=state.get("knowledge", []), text=text
            )

        if (problems or unsupported) and attempts < 1:
            parts = list(problems)
            if unsupported:
                parts.append(
                    "estas afirmaciones no están respaldadas por <knowledge>; quítalas o "
                    f"reformúlalas sin inventar: {_quoted(unsupported)}"
                )
            feedback = "Corrige estos problemas del intento anterior: " + "; ".join(parts) + "."
            return {"validation_feedback": feedback, "attempts": attempts + 1}

        # entrega (también tras un segundo fallo, con aviso visible)
        notes: list[str] = []
        if problems:
            notes.append("Revisa este resultado antes de usarlo: " + "; ".join(problems))
        if unsupported:
            notes.append(
                "Revisa estas frases: no encontré evidencia en tus documentos → "
                + _quoted(unsupported)
            )
        warning = "\n".join(notes) or None
        if email:
            dto = {k: draft.get(k) for k in ("to", "subject", "body", "jobPreview")}
            emit("email_draft", dto)
            content, artifacts = draft.get("raw_text", ""), {"emailDraft": dto}
        else:
            emit("interview_answers", answers)
            content, artifacts = _answers_markdown(answers), {"interviewAnswers": answers}
        if warning:
            emit_text(config, f"\n\n⚠️ {warning}")
            content = f"{content}\n\n⚠️ {warning}"
        return {
            "validation_feedback": None,
            "validation_warning": warning,
            "messages": [ai_message(deps, config, content, artifacts)],
        }

    return validate_output
