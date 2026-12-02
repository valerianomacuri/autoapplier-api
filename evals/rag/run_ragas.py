"""Evals del RAG con Ragas (API `collections`, Ragas >= 0.4).

Para cada fila de `rag_golden.jsonl`: `KnowledgeRetriever` (código de producción) → contextos;
respuesta con el prompt `answer_question` → métricas Faithfulness, AnswerRelevancy,
ContextPrecision (con referencia) y ContextRecall. Falla (exit 1) si alguna media baja del umbral.

    uv run python -m evals.rag.run_ragas
"""

import asyncio
import json
import logging
import math
import sys
from datetime import datetime
from statistics import fmean
from typing import Any

from openai import AsyncOpenAI
from ragas.embeddings.base import embedding_factory
from ragas.llms.base import llm_factory
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

from autoapplier.application.use_cases.knowledge.search_knowledge import SearchKnowledge
from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.nodes.common import text_of
from autoapplier.infrastructure.llm.factory import OpenAiLlmProvider
from autoapplier.infrastructure.llm.prompts import answer_question
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore
from autoapplier.infrastructure.rag.retriever import KnowledgeRetriever
from evals.common import REPORTS, build_stack, load_jsonl, missing_openai_config
from evals.seed import seed

logger = logging.getLogger("evals.ragas")

DATASET_NAME = "autoapplier-rag-golden"
THRESHOLDS = {
    "faithfulness": 0.85,
    "answer_relevancy": 0.70,  # spec 09: 0.80 → 0.70 (ver notas B8)
    "context_precision": 0.75,
    "context_recall": 0.75,
}
CONCURRENCY = 4
RETRIEVAL_K = 5
JUDGE_MAX_TOKENS = 8192  # por defecto 1024: trunca la salida estructurada de los jueces


async def _retrieve_and_answer(stack, user, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recupera contextos y genera la respuesta con el prompt de producción (`answer_question`)."""
    llm = OpenAiLlmProvider(stack.settings).chat(temperature=0.4)
    out: list[dict[str, Any]] = []
    async with stack.sessionmaker() as session:
        search = SearchKnowledge(
            embedder=stack.embedder,
            vectors=PgVectorStore(
                session,
                min_score=stack.settings.min_score,
                mmr_lambda=stack.settings.mmr_lambda,
            ),
        )
        retriever = KnowledgeRetriever(search=search, user_id=user.id, k=RETRIEVAL_K)
        for row in rows:
            docs = await retriever.ainvoke(row["user_input"])
            knowledge = [
                {
                    "id": d.metadata["id"],
                    "content": d.page_content,
                    "source": d.metadata["source"],
                    "kind": d.metadata["kind"],
                    "score": d.metadata["score"],
                }
                for d in docs
            ]
            context = build_context(
                knowledge=knowledge, untrusted=[("questions", row["user_input"])]
            )
            prompt = await answer_question.prompt.ainvoke(
                {
                    "today": stack.clock.now().date().isoformat(),
                    "user_name": user.name,
                    "context": context,
                }
            )
            reply = await llm.ainvoke(prompt)
            out.append(
                row
                | {
                    "response": text_of(reply).strip(),
                    "retrieved_contexts": [d.page_content for d in docs],
                }
            )
    return out


async def _score_rows(settings, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=settings.openai_timeout_s)
    llm = llm_factory(settings.openai_chat_model, client=client, max_tokens=JUDGE_MAX_TOKENS)
    embeddings = embedding_factory("openai", model=settings.openai_embedding_model, client=client)
    faithfulness = Faithfulness(llm=llm)
    relevancy = AnswerRelevancy(llm=llm, embeddings=embeddings)
    precision = ContextPrecision(llm=llm)
    recall = ContextRecall(llm=llm)
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(metric_name: str, call) -> tuple[str, float | None]:
        async with gate:
            try:
                value = (await call).value
            except Exception:
                logger.exception("metric %s failed", metric_name)
                return metric_name, None
        return metric_name, None if value is None or math.isnan(value) else float(value)

    async def score(row: dict[str, Any]) -> dict[str, Any]:
        q, r, ctx, ref = (
            row["user_input"],
            row["response"],
            row["retrieved_contexts"],
            row["reference"],
        )
        results = await asyncio.gather(
            one(
                "faithfulness",
                faithfulness.ascore(user_input=q, response=r, retrieved_contexts=ctx),
            ),
            one("answer_relevancy", relevancy.ascore(user_input=q, response=r)),
            one(
                "context_precision",
                precision.ascore(user_input=q, reference=ref, retrieved_contexts=ctx),
            ),
            one(
                "context_recall",
                recall.ascore(user_input=q, retrieved_contexts=ctx, reference=ref),
            ),
        )
        return row | {"scores": dict(results)}

    return await asyncio.gather(*(score(r) for r in rows))


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for name, threshold in THRESHOLDS.items():
        values = [r["scores"][name] for r in rows if r["scores"].get(name) is not None]
        mean = fmean(values) if values else 0.0
        summary[name] = {
            "mean": round(mean, 4),
            "threshold": threshold,
            "passed": bool(values) and mean >= threshold,
            "scored": len(values),
            "total": len(rows),
        }
    return summary


def print_table(summary: dict[str, dict[str, Any]]) -> None:
    print(f"\n{'métrica':<20}{'media':>8}{'umbral':>8}{'filas':>9}  resultado")
    for name, s in summary.items():
        status = "OK" if s["passed"] else "FALLA"
        print(
            f"{name:<20}{s['mean']:>8.3f}{s['threshold']:>8.2f}"
            f"{s['scored']:>5}/{s['total']:<3}  {status}"
        )


def log_langsmith_experiment(settings, rows: list[dict[str, Any]], summary: dict) -> str | None:
    """Registra la corrida como experimento del dataset `autoapplier-rag-golden` (feedback =
    métricas por fila). Es opcional: sin API key o ante cualquier fallo solo avisa."""
    if not settings.langsmith_api_key:
        print("LangSmith: sin LANGSMITH_API_KEY, no se registra el experimento.")
        return None
    try:
        from langsmith import Client, evaluate

        client = Client(api_key=settings.langsmith_api_key)
        if not client.has_dataset(dataset_name=DATASET_NAME):
            dataset = client.create_dataset(
                DATASET_NAME, description="Preguntas doradas del RAG (persona ficticia)"
            )
            client.create_examples(
                dataset_id=dataset.id,
                examples=[
                    {
                        "inputs": {"user_input": r["user_input"]},
                        "outputs": {"reference": r["reference"]},
                    }
                    for r in rows
                ],
            )
        by_question = {r["user_input"]: r for r in rows}

        def target(inputs: dict) -> dict:  # respuestas ya generadas: el experimento las registra
            row = by_question[inputs["user_input"]]
            return {
                "response": row["response"],
                "retrieved_contexts": row["retrieved_contexts"],
            }

        def make_evaluator(metric: str):
            def evaluator(run, example) -> dict:
                row = by_question.get(example.inputs["user_input"])
                score = row["scores"].get(metric) if row else None
                return {"key": metric, "score": score}

            evaluator.__name__ = metric
            return evaluator

        result = evaluate(
            target,
            data=DATASET_NAME,
            evaluators=[make_evaluator(m) for m in THRESHOLDS],
            experiment_prefix="ragas",
            metadata={
                "prompt_version": answer_question.PROMPT_VERSION,
                "chat_model": settings.openai_chat_model,
                "embedding_model": settings.openai_embedding_model,
                "means": {k: v["mean"] for k, v in summary.items()},
            },
            client=client,
            max_concurrency=1,
        )
        return getattr(result, "experiment_name", None)
    except Exception:
        logger.exception("no se pudo registrar el experimento en LangSmith")
        return None


async def run() -> int:
    stack = build_stack()
    if error := missing_openai_config(stack.settings):
        print(error, file=sys.stderr)
        return 2
    try:
        user = await seed(stack)
        golden = load_jsonl("rag_golden.jsonl")
        print(f"Generando respuestas para {len(golden)} preguntas…")
        rows = await _retrieve_and_answer(stack, user, golden)
        print("Calculando métricas con Ragas…")
        rows = await _score_rows(stack.settings, rows)
    finally:
        await stack.dispose()

    summary = summarize(rows)
    print_table(summary)

    REPORTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    experiment = log_langsmith_experiment(stack.settings, rows, summary)
    report = {
        "date": stamp,
        "chat_model": stack.settings.openai_chat_model,
        "prompt_version": answer_question.PROMPT_VERSION,
        "langsmith_experiment": experiment,
        "summary": summary,
        "rows": rows,
    }
    path = REPORTS / f"ragas-{stamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(f"\nReporte: {path}")
    return 0 if all(s["passed"] for s in summary.values()) else 1


if __name__ == "__main__":
    if sys.platform == "win32":  # psycopg async no funciona con ProactorEventLoop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(run()))
