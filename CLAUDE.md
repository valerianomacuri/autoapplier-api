# autoapplier-api — Instrucciones para Claude Code

Backend del Auto-Applier. Las specs completas están en `docs/specs/`. **Léelas antes de cada fase.**

## Reglas de oro

1. **Alcance cerrado.** Implementa solo lo descrito en `docs/specs/`. Si algo falta o es ambiguo, pregunta; no inventes funcionalidades. Ideas extra → `docs/specs/backlog.md`.
2. **Arquitectura limpia** (ver `01-arquitectura.md`):
   - `domain/` no importa nada del proyecto ni de frameworks (ni FastAPI, ni SQLAlchemy, ni LangChain, ni Pydantic).
   - `application/` importa solo `domain/` y define *ports* (Protocols).
   - `infrastructure/` implementa los ports (FastAPI, SQLAlchemy, LangGraph, OpenAI, Gmail API, pgvector).
   - `main.py` es la *composition root*. El test `tests/architecture/test_layers.py` debe pasar siempre.
3. **Multi-tenant por usuario:** toda consulta a datos de usuario filtra por `user_id`. Nunca devolver datos de otro usuario.
4. **Ninguna acción externa con efectos (enviar email) sin acción explícita del usuario.**
5. Todo el código async (endpoints, repos, LLM, Gmail).

## Comandos

```bash
uv sync                                   # instalar deps
docker compose up -d db                   # Postgres 17 + pgvector
uv run alembic upgrade head               # migraciones
uv run fastapi dev src/autoapplier/main.py  # dev server :8000
uv run ruff check . --fix && uv run ruff format .
uv run pytest -m "not eval"               # unit + integración (rápidos)
uv run pytest -m eval                     # evals DeepEval (usan OpenAI, cuestan dinero)
uv run python -m evals.rag.run_ragas      # evals RAG con Ragas
```

- Añadir dependencias **solo** con `uv add <pkg>` (`uv add --dev <pkg>` para dev). Nunca `pip install`.
- Ruff es el único linter/formatter. No añadir black/isort/flake8.

## Convenciones

- Python 3.12, type hints en todo, `from __future__ import annotations` no necesario.
- Entidades de dominio: `@dataclass(slots=True)`; DTOs de entrada/salida HTTP: Pydantic v2 en `infrastructure/http/schemas/`.
- Errores de dominio en `domain/errors.py`; se traducen a HTTP en `infrastructure/http/error_handlers.py` (formato en `04-api.md`).
- Prompts en `infrastructure/llm/prompts/*.py` como constantes versionadas (`PROMPT_VERSION = "v1"`). Nunca prompts inline en nodos.
- Settings con `pydantic-settings` en `infrastructure/config/settings.py`; nunca leer `os.environ` fuera de ahí.
- Logs estructurados JSON con `request_id`, `user_id`, `conversation_id`. Nunca loguear tokens, CV completo ni emails completos.
- Tests: `pytest` + `pytest-asyncio`; integración contra la DB de `docker compose` (`DATABASE_URL_TEST`).

## Definición de terminado (cada fase)

- [ ] `uv run ruff check .` y `uv run ruff format --check .` sin errores
- [ ] `uv run pytest -m "not eval"` en verde (incluye test de capas)
- [ ] Migración Alembic creada si cambió el esquema
- [ ] Endpoints nuevos coinciden con `docs/specs/04-api.md`
- [ ] Criterios de aceptación de la fase cumplidos
