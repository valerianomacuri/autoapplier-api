from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from autoapplier.application.use_cases.jobs.save_job_posting import SaveJobPosting
from autoapplier.domain.errors import DomainError
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.mappers import apply_edits, job_to_dto, job_to_input
from autoapplier.infrastructure.agent.nodes.common import (
    ai_message,
    emit,
    emit_text,
    status,
    user_id_of,
)
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.db.repositories.auth_repositories import SqlUnitOfWork
from autoapplier.infrastructure.db.repositories.job_repository import SqlJobPostingRepository


def make_confirm_save_job(deps: AgentDeps):
    async def confirm_save_job(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        job = state["job"] or {}
        # Solo lectura: el nodo se re-ejecuta al reanudar, así que debe ser idempotente.
        async with deps.sessionmaker() as session:
            duplicate = await SqlJobPostingRepository(session).find_duplicate(
                UUID(user_id_of(config)),
                company=job.get("company") or "",
                position=job.get("position") or "",
                url=job.get("url"),
            )
        answer = interrupt(
            {
                "type": "confirm_save_job",
                "job": job_to_dto(job),
                "duplicateOf": str(duplicate.id) if duplicate else None,
                "error": state.get("job_error"),
            }
        )
        if answer.get("decision") == "approve":
            return {"job_decision": "approved", "job_edits": answer.get("edits") or None}
        update: dict[str, Any] = {"job_decision": "rejected", "job_edits": None, "job_error": None}
        if not answer.get("silent"):
            text = "Entendido, no guardé la posición."
            emit_text(config, text)
            update["messages"] = [ai_message(deps, config, text)]
        return update

    return confirm_save_job


def make_save_job(deps: AgentDeps):
    async def save_job(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("saving")
        job = apply_edits(state["job"] or {}, state.get("job_edits"))
        try:
            data = job_to_input(job)
            async with deps.sessionmaker() as session:
                saved = await SaveJobPosting(
                    jobs=SqlJobPostingRepository(session),
                    clock=deps.clock,
                    uow=SqlUnitOfWork(session),
                ).execute(UUID(user_id_of(config)), data)
        except DomainError as exc:
            # vuelve a confirm_save_job con el error y las ediciones del usuario
            return {"job": job, "job_edits": None, "job_decision": None, "job_error": exc.message}
        emit("job_saved", {"jobId": str(saved.id)})
        text = f"Guardé «{saved.position}» de {saved.company} en tus posiciones."
        emit_text(config, text)
        return {
            "job": job,
            "job_edits": None,
            "job_error": None,
            "saved_job_id": str(saved.id),
            "messages": [ai_message(deps, config, text, {"savedJobId": str(saved.id)})],
        }

    return save_job
