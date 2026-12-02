"""Respuestas de entrevista escritas (10 sets de 1 a 3 preguntas)."""

import pytest
from deepeval.test_case import LLMTestCase
from evals.common import load_jsonl
from tests.evals.agent import metrics
from tests.evals.agent.checks import assert_metrics

SETS = load_jsonl("interview_questions.jsonl")


@pytest.mark.parametrize("item", SETS, ids=[s["id"] for s in SETS])
async def test_interview_answers(harness, judge, item):
    questions = item["questions"]
    numbered = "\n".join(f"{i}) {q}" for i, q in enumerate(questions, start=1))
    run = await harness.send(f"Responde estas preguntas de una entrevista escrita:\n{numbered}")

    assert run.intent == "interview_answers"
    answers = run.state.get("interview_answers") or []
    assert len(answers) == len(questions), f"{len(answers)} respuestas para {len(questions)}"

    case = LLMTestCase(
        input="\n".join(questions),
        actual_output="\n\n".join(f"### {a['question']}\n{a['answer']}" for a in answers),
        retrieval_context=run.knowledge_texts,
    )
    await assert_metrics(
        case,
        [
            metrics.answer_relevancy(judge),
            metrics.faithfulness(judge, metrics.INTERVIEW_FAITHFULNESS),
            metrics.interview_quality(judge),
        ],
        label=item["id"],
    )
