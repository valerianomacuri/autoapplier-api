from typing import Any

from langchain_core.runnables import RunnableConfig

from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.mappers import job_from_extraction
from autoapplier.infrastructure.agent.nodes.common import render, status
from autoapplier.infrastructure.agent.schemas import ExtractedJob, QuestionList
from autoapplier.infrastructure.agent.state import AgentState
from autoapplier.infrastructure.llm.prompts import extract_job as extract_prompt
from autoapplier.infrastructure.llm.prompts import parse_questions as questions_prompt

MAX_QUESTIONS = 10


def make_extract_job(deps: AgentDeps):
    extractor = deps.llm.structured(ExtractedJob, temperature=0.0)

    async def extract_job(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("extracting_job")
        jd = state.get("job_description") or state["user_input"]
        # el extractor no ve el CV (contexto mínimo suficiente)
        context = build_context(untrusted=[("job_description", jd)])
        extracted: ExtractedJob = await extractor.ainvoke(
            await render(extract_prompt.prompt, deps, config, context)
        )
        return {"job": job_from_extraction(extracted, jd)}

    return extract_job


def make_parse_questions(deps: AgentDeps):
    parser = deps.llm.structured(QuestionList, temperature=0.0)

    async def parse_questions(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        status("extracting_job", "Identificando tus preguntas…")
        raw = state.get("questions_raw") or state["user_input"]
        context = build_context(untrusted=[("questions", raw)])
        parsed: QuestionList = await parser.ainvoke(
            await render(questions_prompt.prompt, deps, config, context)
        )
        questions = [q.strip() for q in parsed.questions if q.strip()][:MAX_QUESTIONS]
        return {"questions": questions or [raw.strip()]}

    return parse_questions
