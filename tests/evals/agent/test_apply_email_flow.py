"""Flujo completo «JD → email» con el grafo real (10 JDs)."""

import pytest
from deepeval.test_case import LLMTestCase, ToolCall
from evals.common import load_jsonl
from tests.evals.agent import metrics
from tests.evals.agent.checks import assert_metrics, search_tool_calls, word_count

JDS = [jd for jd in load_jsonl("job_descriptions.jsonl") if not jd["injection"]]


@pytest.mark.parametrize("jd", JDS, ids=[jd["id"] for jd in JDS])
async def test_apply_email_flow(harness, judge, jd):
    run = await harness.send(jd["text"])

    # el agente investigó en la base de conocimiento (≥ 1 vez) y terminó pidiendo guardar la JD
    assert run.intent == "apply_email"
    assert any(c["name"] == "search_knowledge_base" for c in run.tool_calls)
    assert run.email_draft, f"no hubo email; nodos: {run.nodes}"
    assert run.interrupt
    assert run.interrupt["type"] == "confirm_save_job"
    assert 80 <= word_count(run.email_draft["body"]) <= 300, "cuerpo fuera de rango"

    case = LLMTestCase(
        input=jd["text"],
        actual_output=run.email_text,
        tools_called=search_tool_calls(run.tool_calls),
        expected_tools=[ToolCall(name="search_knowledge_base")],
        retrieval_context=run.knowledge_texts,
    )
    faithfulness_case = LLMTestCase(
        input=jd["text"],
        actual_output=run.email_draft["body"],
        retrieval_context=run.knowledge_texts,
    )
    await assert_metrics(
        case,
        [metrics.task_completion(judge), metrics.tool_correctness(), metrics.email_quality(judge)],
        label=jd["id"],
    )
    await assert_metrics(
        faithfulness_case, [metrics.faithfulness(judge, metrics.EMAIL_FAITHFULNESS)], label=jd["id"]
    )
