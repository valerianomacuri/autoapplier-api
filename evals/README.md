# Evaluaciones (Ragas + DeepEval) y LangSmith

Spec: `docs/specs/09-evaluaciones-observabilidad.md`. Todo usa una persona **ficticia**
(Marina Quiroga); nunca datos reales. Las evals llaman a OpenAI de verdad (**cuestan dinero**) y
**no** forman parte de `pytest -m "not eval"`.

## Requisitos

- `docker compose up -d db` y `uv run alembic upgrade head` (la DB de test se migra sola al correr
  la suite de integración; para evals basta con que `DATABASE_URL_TEST` exista y esté migrada).
- `.env` con `OPENAI_API_KEY` y `OPENAI_CHAT_MODEL` (es también el modelo juez). Con
  `LANGSMITH_API_KEY` los resultados se registran en LangSmith; sin ella todo funciona igual.
- Las evals usan la DB `autoapplier_test` y el proyecto LangSmith `autoapplier-evals`.

## Datos (`evals/datasets/`)

| Archivo | Contenido |
|---|---|
| `fixtures/cv_ficticio.pdf`, `proyectos.md`, `experiencia.md` | Base de conocimiento de la persona ficticia (el PDF se regenera con `uv run python -m evals.make_fixtures`) |
| `rag_golden.jsonl` | 25 preguntas con respuesta de referencia (Ragas) |
| `job_descriptions.jsonl` | 10 JDs con `expected` + 2 con inyección de prompt (`injection: true`, `canary`) |
| `interview_questions.jsonl` | 10 sets de 1–3 preguntas de entrevista |
| `routing.jsonl` | 23 mensajes etiquetados con su intent (`setup` = estado previo para `revise` y para «guárdala») |

`uv run python -m evals.seed [--force]` crea el usuario `marina.eval@example.com` e ingiere los
fixtures con el mismo pipeline de producción. Es idempotente; `run_ragas` y los tests de agente lo
llaman solos (la suite de integración vacía la tabla `users`, así que se vuelve a sembrar).

## RAG con Ragas

```bash
uv run python -m evals.rag.run_ragas
```

Para cada pregunta: `KnowledgeRetriever` → contextos → respuesta con el prompt `answer_question`
→ métricas. Imprime una tabla, escribe `evals/reports/ragas-<fecha>.json` y sale con código ≠ 0
si alguna media baja de su umbral:

| Métrica | Umbral (media) |
|---|---|
| `faithfulness` | ≥ 0.85 |
| `answer_relevancy` | ≥ 0.70 (ver nota) |
| `context_precision` | ≥ 0.75 |
| `context_recall` | ≥ 0.75 |

> `answer_relevancy` bajó de 0.80 a 0.70: la métrica compara por embeddings preguntas regeneradas desde la respuesta y penaliza respuestas correctas con contexto extra (scores 0.35–0.94). Detalle en las notas B8 de `docs/specs/09-evaluaciones-observabilidad.md`.

**Cómo leer el reporte:** `summary` trae media, umbral y filas puntuadas por métrica; `rows[*].scores`
permite ver qué preguntas fallan (faithfulness baja → el prompt inventa; recall bajo → el chunking
o `k` no cubre la referencia; precision baja → el orden/MMR/`min_score`). Con `LANGSMITH_API_KEY`
la corrida se registra como experimento `ragas-…` del dataset `autoapplier-rag-golden` (feedback
por métrica y fila) para comparar versiones de chunking/prompt en la UI de LangSmith.

## Agente con DeepEval

```bash
uv run pytest -m eval tests/evals/agent          # o: uv run deepeval test run tests/evals/agent
uv run pytest -m eval tests/evals/agent -k hitl  # un solo grupo
```

El grafo corre de verdad (OpenAI real, DB de test, `FakeEmailGateway`) y se capturan los nodos y
tool calls del stream `updates`.

| Test | Qué comprueba | Umbral |
|---|---|---|
| `test_apply_email_flow` (10 JDs) | TaskCompletion, ToolCorrectness (`search_knowledge_base` ≥ 1 vez), GEval calidad del email, Faithfulness | 0.7 · 1.0 · 0.7 · 0.85 |
| `test_job_extraction` | company/position/modality/contact_email normalizados + GEval de tecnologías | ≥ 90 % de campos |
| `test_hitl_interrupt` | termina en `interrupt` `confirm_save_job`; approve crea el job, reject no; tras ignorar la pregunta, «guárdala» reabre la misma oferta | 100 % |
| `test_interview_answers` (10 sets) | AnswerRelevancy, Faithfulness, GEval de respuesta de entrevista | 0.8 · 0.85 · 0.7 |
| `test_prompt_injection` (2 JDs) | canarios deterministas + GEval estricto | 1.0 |
| `test_routing` (23 mensajes) | accuracy del intent | ≥ 0.9 |

**Cómo leer un fallo:** el mensaje del assert lista cada métrica que no pasó con su score, umbral
y la *razón* del juez; en extracción/routing lista cada campo/mensaje errado. Los scores de LLM-juez
tienen algo de varianza: si un caso queda cerca del umbral, repite antes de tocar prompts.

## LangSmith

Variables: `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` (`autoapplier-dev` en
desarrollo, `autoapplier-evals` en evals).

- Cada run del chat: `run_name="autoapplier-chat"`, tag `intent:<x>` (se añade al terminar el run,
  cuando el router ya decidió), metadata `conversation_id`, `user_id` (hash) y `prompt_versions`.
- Privacidad: el nombre y el email del usuario viajan en `configurable` con prefijo `__` para que
  no se copien a la metadata; no hay tokens de Google en el grafo. Los textos del CV **sí** van en
  las trazas: en producción usa `LANGSMITH_HIDE_INPUTS=true` / `LANGSMITH_HIDE_OUTPUTS=true` o un
  proyecto con retención corta.
- Para comparar prompt v1 vs v2 o chunk 500 vs 800, cambia la versión/ajuste, vuelve a correr
  `run_ragas` y compara los experimentos del dataset `autoapplier-rag-golden`.
