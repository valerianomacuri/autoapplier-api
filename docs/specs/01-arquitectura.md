# 01 · Arquitectura (backend)

## Stack y versiones

| Área | Elección |
|---|---|
| Runtime | Python 3.12 |
| Paquetes | **uv** (`pyproject.toml` + `uv.lock`) |
| Lint/format | **Ruff** |
| API | FastAPI + Uvicorn (`fastapi[standard]`) |
| ORM / migraciones | SQLAlchemy 2.0 async + Alembic; driver `psycopg[binary,pool]` v3 (`postgresql+psycopg://`) |
| DB | PostgreSQL 17 + extensión **pgvector** (imagen `pgvector/pgvector:pg17`); tipo `Vector` vía paquete `pgvector` (`pgvector.sqlalchemy`) |
| LLM | OpenAI vía `langchain-openai` (`ChatOpenAI`, `OpenAIEmbeddings`) |
| Orquestación | `langchain`, `langgraph`, checkpointer `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) y `AsyncPostgresStore` para artifacts mutables |
| Observabilidad | LangSmith (tracing por variables de entorno) + logging JSON |
| Gmail | Gmail API v1 vía `httpx` (`users.messages.send`, `users.drafts.create`) |
| Auth | `authlib` o `google-auth` (verificación ID token + refresh), `pyjwt`, `cryptography` (Fernet) |
| Parsing docs | `pypdf`, `python-docx` |
| Evals | `ragas` (≥0.4, API de *collections*), `deepeval` |
| Tests | `pytest`, `pytest-asyncio`, `httpx` |

> Versiones: fija las últimas estables al hacer `uv add`. Si una API de LangGraph/Ragas/DeepEval difiere de lo escrito aquí, sigue la documentación oficial de la versión instalada y anota el cambio en este archivo.

## Capas (Clean Architecture)

```
          ┌───────────────────────────────────────────────┐
          │ infrastructure                                │
          │  http (FastAPI) · db (SQLAlchemy) · agent     │
          │  (LangGraph) · llm · rag · gmail · auth · ... │
          │   ┌───────────────────────────────────────┐   │
          │   │ application                            │   │
          │   │  use_cases · ports (Protocols) · dto   │   │
          │   │   ┌───────────────────────────────┐    │   │
          │   │   │ domain                         │    │   │
          │   │   │  entities · value_objects ·    │    │   │
          │   │   │  repositories (ports) · errors │    │   │
          │   │   └───────────────────────────────┘    │   │
          │   └───────────────────────────────────────┘   │
          └───────────────────────────────────────────────┘
   Dependencias solo hacia adentro. main.py = composition root.
```

## Estructura de carpetas

```
autoapplier-api/
├── CLAUDE.md
├── pyproject.toml            # uv + ruff + pytest config
├── uv.lock
├── .env.example
├── docker-compose.yml        # servicio db (pgvector/pgvector:pg17) + volumen
├── alembic.ini
├── alembic/                  # env.py usa los modelos ORM de infrastructure/db/models
├── docs/specs/
├── evals/
│   ├── datasets/             # golden sets (jsonl) + documentos fixture
│   └── rag/run_ragas.py
├── storage/                  # archivos subidos (gitignored)
├── src/autoapplier/
│   ├── main.py               # create_app(): DI, routers, middlewares, lifespan
│   ├── domain/
│   │   ├── entities/         # user.py, job_posting.py, knowledge_document.py,
│   │   │                     # application_day.py, interview.py, conversation.py
│   │   ├── value_objects/    # role.py, modality.py, interview_type.py, salary.py
│   │   ├── repositories/     # Protocols: UserRepository, JobPostingRepository, ...
│   │   └── errors.py         # NotFound, Forbidden, ValidationError, Conflict, ...
│   ├── application/
│   │   ├── ports/            # Embedder, VectorStore, DocumentParser, FileStorage,
│   │   │                     # EmailGateway, TokenService, GoogleIdentityProvider,
│   │   │                     # GoogleCredentialsStore, AgentRunner, Clock
│   │   ├── dto/
│   │   └── use_cases/
│   │       ├── auth/         # login_with_google, refresh_session, logout
│   │       ├── admin/        # list_users, change_user_role
│   │       ├── jobs/         # save_job_posting, list, get, update, delete
│   │       ├── applications/ # add_applications, set_day_count, delete_day, list_days
│   │       ├── interviews/   # create, list, update, delete
│   │       ├── dashboard/    # get_summary, get_series
│   │       ├── knowledge/    # upload_document, ingest_document, list, delete
│   │       ├── chat/         # create_conversation, list, get_history, send_message, resume
│   │       └── email/        # get_capabilities, create_gmail_draft, send_gmail_email
│   └── infrastructure/
│       ├── config/settings.py
│       ├── db/               # engine.py, session.py, models/*.py, repositories/*.py
│       ├── auth/             # jwt_service.py, google_oauth.py, fernet_cipher.py, rbac.py
│       ├── llm/              # factory.py (ChatOpenAI con fallback), prompts/*.py
│       ├── rag/              # parsers.py, chunker.py, embedder.py, pgvector_store.py, retriever.py
│       ├── agent/            # state.py, graph.py, nodes/*.py, guardrails/*.py, checkpointer.py, artifact_store.py, runner.py
│       ├── gmail/            # gmail_api_gateway.py (UI), gmail_mcp_gateway.py (agente, MCP)
│       ├── storage/          # local_file_storage.py
│       ├── observability/    # logging.py, request_id.py, tracing.py
│       └── http/
│           ├── routers/      # auth, admin, jobs, applications, interviews, dashboard,
│           │                 # knowledge, chat, email, health
│           ├── schemas/      # Pydantic request/response
│           ├── dependencies.py  # get_current_user, require_role, get_session, use case providers
│           ├── sse.py        # helpers SSE
│           └── error_handlers.py
└── tests/
    ├── architecture/test_layers.py   # falla si domain/application importan capas externas
    ├── unit/
    ├── integration/
    └── evals/agent/                  # DeepEval (marker "eval")
```

## Regla de dependencias (test obligatorio)

`tests/architecture/test_layers.py` recorre los `.py` con `ast` y falla si:

- `autoapplier.domain.*` importa `autoapplier.application|infrastructure` o cualquier paquete de terceros (excepto stdlib).
- `autoapplier.application.*` importa `autoapplier.infrastructure` o `fastapi`, `sqlalchemy`, `langchain*`, `langgraph*`, `openai`, `pydantic`.

## Inyección de dependencias

- Sin framework de DI. `main.py` construye singletons (engine, sessionmaker, embedder, checkpointer, graph compilado) en el `lifespan` y los guarda en `app.state`.
- `infrastructure/http/dependencies.py` expone funciones `Depends` que crean repositorios por request (con `AsyncSession`) y casos de uso.

## Configuración (`.env.example`)

```dotenv
APP_ENV=dev
API_BASE_URL=http://localhost:8000
FRONTEND_URL=http://localhost:5173
CORS_ORIGINS=http://localhost:5173

DATABASE_URL=postgresql+psycopg://autoapplier:autoapplier@localhost:5432/autoapplier
DATABASE_URL_TEST=postgresql+psycopg://autoapplier:autoapplier@localhost:5432/autoapplier_test

JWT_SECRET=change-me-64-bytes
JWT_ACCESS_TTL_MIN=15
JWT_REFRESH_TTL_DAYS=7
FERNET_KEY=generate-with-Fernet.generate_key()

GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback
ADMIN_EMAILS=tu.email@gmail.com          # se crean con rol admin al primer login

OPENAI_API_KEY=
OPENAI_CHAT_MODEL=                        # modelo principal con tool-calling + structured outputs
OPENAI_FALLBACK_MODEL=                    # modelo de respaldo
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
OPENAI_TIMEOUT_S=60
OPENAI_MAX_RETRIES=3


LANGSMITH_TRACING=true
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=autoapplier-dev

STORAGE_DIR=./storage
MAX_UPLOAD_MB=10
```

## Ruff (`pyproject.toml`)

```toml
[tool.ruff]
line-length = 100
target-version = "py312"
src = ["src", "tests", "evals"]

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "N", "S", "ASYNC", "SIM", "RUF", "PT", "C4", "RET"]
ignore = ["S101"]            # assert permitido en tests

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S"]

[tool.ruff.format]
quote-style = "double"

[tool.pytest.ini_options]
asyncio_mode = "auto"
markers = ["eval: evaluaciones con LLM real (lentas, cuestan dinero)"]
```
