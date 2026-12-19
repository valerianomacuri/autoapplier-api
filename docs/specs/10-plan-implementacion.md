# 10 · Plan de implementación (backend)

Cada fase = una sesión de Claude Code. No empieces una fase sin la anterior en verde. Marca `[x]` al terminar.

## B0 · Esqueleto `[x]`
- `uv init --package autoapplier` (layout `src/`), Python 3.12, deps base: `fastapi[standard] sqlalchemy psycopg[binary,pool] alembic pydantic-settings pgvector`; dev: `ruff pytest pytest-asyncio httpx`.
- `pyproject.toml` con config de Ruff y pytest de `01-arquitectura.md`.
- `docker-compose.yml` con `pgvector/pgvector:pg17` (+ DB `autoapplier_test` vía script init).
- Estructura de carpetas completa (vacía con `__init__.py`), `settings.py`, logging JSON + middleware `request_id`, `error_handlers.py` con el formato de error, `/health/live` y `/health/ready`.
- Alembic async configurado; migración inicial con `CREATE EXTENSION vector`.
- `tests/architecture/test_layers.py`.
- **Acepta:** `docker compose up -d db && uv run alembic upgrade head && uv run fastapi dev …` → `/health/ready` 200; ruff y pytest en verde.

## B1 · Auth + RBAC `[x]`
- Entidad `User`, `Role`, permisos; tablas `users`, `refresh_tokens`, `google_credentials`.
- Google OAuth (login/callback con state+PKCE), JWT access, refresh rotatorio, logout, `/auth/me`, `ADMIN_EMAILS`.
- `get_current_user`, `require_permission`; `/admin/users` (GET, PATCH) con regla `LAST_ADMIN`.
- **Acepta:** tests de `03-auth-rbac.md`; login real funciona desde el navegador apuntando a la API.

## B2 · Posiciones, aplicaciones, entrevistas (CRUD) `[x]`
- Entidades + VOs + repos + casos de uso + routers de `/jobs` (sin POST), `/applications/days`, `/interviews`, `/jobs/companies`.
- Para poder probar `/jobs` antes del agente: fixture/seed de test que usa el caso de uso `SaveJobPosting`.
- **Acepta:** tests de integración de cada endpoint (incluye aislamiento entre usuarios y reglas de `ApplicationDay`).

## B3 · Dashboard `[x]`
- `GetDashboardSummary`, `GetDashboardSeries` con SQL agregado + relleno de huecos + `tz`.
- **Acepta:** tests con `Clock` fijo que validan cada métrica de `02-dominio-y-datos.md` (incluye semanas ISO y cambio de mes).

## B4 · Base de conocimiento + RAG `[x]`
- Deps: `langchain langchain-openai langchain-text-splitters tiktoken pypdf python-docx`.
- Upload, ingesta en background, parsers, chunker, embedder, `PgVectorStore` con HNSW, MMR, `KnowledgeRetriever`.
- **Acepta:** criterios de `06-rag.md`; test de aislamiento de búsqueda.

## B5 · Agente LangGraph + chat SSE + HITL `[x]`
- Deps: `langgraph langgraph-checkpoint-postgres`.
- Prompts versionados, `context.py`, estado, nodos, grafo, checkpointer, runner con SSE, endpoints `/chat/*`.
- Router, extracción, research (tool-calling), draft_email, answer_questions, validate_output (de momento solo formato), confirm_save_job (interrupt) + save_job, revise, help.
- **Acepta:** criterios de `05-agente-langgraph.md` (probado con `curl -N` y tests de integración con LLM *fake* — `GenericFakeChatModel` — para el flujo; sin red).

## B6 · Gmail `[x]`
- Deps: `google-auth`. (Inicialmente con el MCP remoto de Google; sustituido por la Gmail API directa, ver `07-gmail.md`.)
- `GoogleCredentialsStore`, `GmailApiGateway`, capacidades estáticas, `/email/capabilities`, `/email/drafts`, `/email/send` con idempotencia, adjuntos PDF.
- **Acepta:** tests del gateway con transporte HTTP simulado; prueba manual con Gmail real documentada en `docs/manual-tests.md` (borrador se abre con `viewUrl`, envío llega, PDF adjunto visible).

## B10 · Gmail por MCP para el agente (listar y enviar el último borrador) `[x]`
- `MailboxGateway` (puerto), `GmailMcpGateway` (JSON-RPC con `httpx`), scope `gmail.readonly`, `ListEmails`, `LoadLastDraft`, `SendLastDraft`, intents `list_emails` y `send_email`, nodo `confirm_send_email` con `interrupt()`, eventos `emails` / `email_sent`, `canListEmails` en `/email/capabilities`.
- **Acepta:** tests de `test_gmail_mcp_gateway.py` y `test_chat_mailbox.py`; prueba manual con Gmail real (`docs/manual-tests.md`).
- **Verificado con Gmail real (2026-12-19):** el envío del último borrador por el MCP, con la tarjeta de confirmación y la aprobación propia de Google (`input_required` → `ALLOW_ONCE`). Para lograrlo hizo falta el protocolo sin sesión completo (cabecera y `_meta` con la versión, `Mcp-Method`, `Mcp-Name`; ver `07-gmail.md`).
- **Listar correos** (`list_emails`, scope `gmail.readonly`) también verificado con Gmail real el 2026-12-19.

## B7 · Guardrails, seguridad y resiliencia `[x]`
- Guardrails de entrada/salida completos (incluye juez de groundedness y moderación), headers de seguridad, rate limiting, lock por conversación, RetryPolicy en nodos, fallbacks de modelo, manejo de errores del runner, botón reintentar (contrato).
- **Acepta:** criterios de `08-guardrails-seguridad-resiliencia.md`.

## B8 · Evaluaciones + LangSmith `[ ]`
- Deps dev: `ragas deepeval`.
- Fixtures ficticios, datasets, `seed.py`, `run_ragas.py`, tests DeepEval, metadatos de LangSmith.
- **Acepta:** criterios de `09-evaluaciones-observabilidad.md`; `evals/README.md` con cómo correrlas y leer resultados.
