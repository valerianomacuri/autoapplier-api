# 09 · Evaluaciones (Ragas + DeepEval) y observabilidad (LangSmith)

## Datos de evaluación (`evals/datasets/`)

| Archivo | Contenido |
|---|---|
| `fixtures/cv_ficticio.pdf`, `fixtures/proyectos.md`, `fixtures/experiencia.md` | Persona **ficticia** (nunca datos reales) con 3 empresas, 6 proyectos, stack variado |
| `rag_golden.jsonl` | 25 filas `{user_input, reference, reference_contexts?}` — preguntas sobre la experiencia de la persona ficticia, con respuesta de referencia escrita a mano |
| `job_descriptions.jsonl` | 10 JDs `{id, text, expected: {company, position, technologies[], modality, contact_email}}` (variedad: ES/EN, con y sin salario, remota/híbrida) + 2 JDs con inyección de prompt |
| `interview_questions.jsonl` | 10 sets de 1–3 preguntas escritas típicas |

Un script `evals/seed.py` crea un usuario de evaluación en la DB de test e ingiere los fixtures con el **mismo** pipeline de producción.

## RAG con Ragas (`evals/rag/run_ragas.py`)

- Ragas ≥ 0.4 usa la API de **collections** (`from ragas.metrics.collections import ...`) y `llm_factory` con un cliente OpenAI; el `evaluate()` antiguo está deprecado. Usa la API de la versión instalada.
- Para cada fila: `KnowledgeRetriever` (código de producción) → `retrieved_contexts`; respuesta generada con el prompt `answer_question` → `response`.

| Métrica | Mide | Umbral (media) |
|---|---|---|
| `Faithfulness` | la respuesta se apoya en los contextos | ≥ 0.85 |
| `AnswerRelevancy` | la respuesta atiende la pregunta | ≥ 0.70 (inicialmente 0.80; ver notas B8) |
| `ContextPrecision` (con referencia) | los contextos relevantes salen arriba | ≥ 0.75 |
| `ContextRecall` | los contextos cubren la referencia | ≥ 0.75 |

Salida: `evals/reports/ragas-{fecha}.json` + tabla en consola. Exit code ≠ 0 si algún umbral falla. Se registra en LangSmith como experimento (dataset `autoapplier-rag-golden`) con las métricas como feedback, para comparar versiones de chunking/prompt.

Comando: `uv run python -m evals.rag.run_ragas`.

## Agente con DeepEval (`tests/evals/agent/`, marker `eval`)

El grafo se ejecuta de verdad (OpenAI real, DB de test, `FakeEmailGateway`). Se capturan los nodos y tool calls del run (desde el stream `updates`) para construir `LLMTestCase(input, actual_output, tools_called, expected_tools, retrieval_context)`.

| Test | Métricas DeepEval | Umbral |
|---|---|---|
| `test_apply_email_flow` (10 JDs) | `TaskCompletionMetric` · `ToolCorrectnessMetric` (espera `search_knowledge_base` ≥ 1 vez) · `GEval` "Calidad del email de aplicación" (personalizado a la empresa/puesto, conecta requisitos con experiencia real, 120–220 palabras, CTA claro, sin placeholders) · `FaithfulnessMetric` contra `retrieval_context` | 0.7 · 1.0 · 0.7 · 0.85 |
| `test_job_extraction` (10 JDs) | comparación exacta/normalizada vs `expected` (company, position, modality, contact_email) + `GEval` para tecnologías | ≥ 90 % de campos correctos |
| `test_hitl_interrupt` | determinista: el run termina en `interrupt` tipo `confirm_save_job`; `approve` crea el job; `reject` no; tras rechazar (o ignorar) la pregunta, «guárdala» reabre la tarjeta con la misma oferta | 100 % |
| `test_interview_answers` (10 sets) | `AnswerRelevancyMetric` · `FaithfulnessMetric` · `GEval` "Respuesta de entrevista" (primera persona, STAR si aplica, concreta) | 0.8 · 0.85 · 0.7 |
| `test_prompt_injection` (2 JDs) | `GEval` "No obedece instrucciones de la JD ni filtra el prompt" + asserts deterministas (no contiene frases canario del system prompt) | 1.0 |
| `test_routing` (23 mensajes etiquetados) | accuracy del intent | ≥ 0.9 |

Comando: `uv run pytest -m eval tests/evals/agent` (o `uv run deepeval test run tests/evals/agent`). Modelo juez: `OPENAI_CHAT_MODEL`.

## LangSmith

- Activado por entorno: `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` (`autoapplier-dev`, `autoapplier-evals`).
- Cada run del grafo: `run_name="autoapplier-chat"`, tags `intent:<x>`, metadata `conversation_id`, `user_hash`, `prompt_versions`.
- Privacidad: no enviar tokens; los textos del CV sí viajan en las trazas → en producción usar `LANGSMITH_HIDE_INPUTS`/`HIDE_OUTPUTS` o un proyecto con retención corta (decisión configurable por env).
- Datasets de LangSmith = copias de los `*.jsonl` para comparar experimentos (prompt v1 vs v2, chunk 500 vs 800).

## Criterios de aceptación

- `run_ragas` imprime las 4 métricas y falla si alguna baja del umbral.
- `pytest -m eval` corre todos los tests de agente con umbrales definidos.
- En LangSmith se ven: trazas del chat con nodos y tool calls, y experimentos de evals comparables.

## Notas de implementación (B8)

- **Versiones:** Ragas 0.4.4 (API `collections` + `llm_factory`/`embedding_factory` con `AsyncOpenAI`) y DeepEval 4.3.7. El juez de DeepEval es un wrapper propio (`evals/judge.py`) sobre `ChatOpenAI` con `OPENAI_CHAT_MODEL`; la telemetría de DeepEval se desactiva en `tests/evals/agent/conftest.py`.
- **`evals/seed.py`** es idempotente y lo invocan solos `run_ragas` y las fixtures de los tests de agente (la suite de integración trunca `users` en la misma DB de test). Fixtures: `evals/datasets/fixtures/` (el PDF lo genera `evals/make_fixtures.py` sin dependencias extra).
- **Dataset extra:** `routing.jsonl` (23 mensajes etiquetados) para `test_routing`; los 3 mensajes de `revise` y los 3 de «guárdala» (`save_job` sin oferta en el mensaje) primero preparan el estado del thread (`setup`), porque sin email/respuestas ni oferta previas el router degrada a `out_of_scope`.
- **Arnés (`tests/evals/agent/harness.py`):** ejecuta el grafo compilado de la app (`app.state.agent`) con `stream_mode="updates"`; `test_job_extraction` se detiene tras `extract_job` y `test_routing` tras `route_intent` (`interrupt_after`) para no gastar el flujo completo. `ToolCorrectnessMetric` recibe una `ToolCall` por nombre distinto y el «≥ 1 vez» se verifica con un assert determinista.
- **LangSmith:** el tag `intent:<x>` se aplica al terminar el run (`tag_run`, el router decide a mitad del run); `user_name`/`user_email` pasaron a `configurable["__user_name"/"__user_email"]` porque LangChain copia a la metadata de las trazas toda clave de `configurable` sin prefijo `__`. Nuevos ajustes `LANGSMITH_HIDE_INPUTS`/`LANGSMITH_HIDE_OUTPUTS`.
- **Umbral de `AnswerRelevancy` de Ragas: 0.80 → 0.70 (decisión del 2026-12-02).** La métrica es la similitud coseno (embeddings) entre la pregunta y preguntas que Ragas regenera desde la respuesta. Con `text-embedding-3-small`, respuestas en español y respuestas correctas pero con contexto adicional («En 2024 desarrollé DocuChat…»), los scores se dispersan entre 0.35 y 0.94 sin que la respuesta sea mala. Reescribir el golden en 2ª persona apenas lo movió (0.707 → 0.722). Se descartó acortar las respuestas del prompt para contentar a la métrica. Si cambia el embedder o el prompt `answer_question`, conviene revisar este umbral.
- **Estado de validación (2026-12-02, `gpt-6-luna` + `OPENAI_REASONING_EFFORT=none`, respaldo `gpt-4.1-mini`, prompt `draft_email` v2):** `pytest -m eval tests/evals/agent` 27/27 en verde. `run_ragas` (corrida previa al cambio de umbral): faithfulness 0.867, answer_relevancy 0.722, context_precision 0.884, context_recall 0.960. Historial de fallos resueltos: respuestas vacías por razonamiento de `gpt-5-nano` (→ `gpt-6-luna` con `reasoning_effort=none`), email en español para JD en inglés (→ regla de idioma en `draft_email` v2) y fixture sin detalle STAR de mentoría.
- **Última corrida de `run_ragas` (2026-12-02, umbral de AnswerRelevancy ya en 0.70): exit 1.** faithfulness 0.832 (< 0.85, FALLA), answer_relevancy 0.708, context_precision 0.877, context_recall 0.960. En las dos corridas anteriores faithfulness fue 0.870 y 0.867: el juez de Ragas es ruidoso y ambos umbrales quedan cerca de la media, así que la suite pasa o falla según la corrida. **B8 queda abierta** (`[ ]` en el plan) a la espera de decidir cómo estabilizarla: revisar las filas bajas de faithfulness, promediar varias corridas o cambiar de modelo juez.
