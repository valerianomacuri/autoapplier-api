"""Piezas compartidas por `seed.py`, `rag/run_ragas.py` y `tests/evals/agent`.

Las evals usan la DB de test (`DATABASE_URL_TEST`), OpenAI real y el pipeline de producción.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from autoapplier.application.ports.auth import Clock
from autoapplier.application.ports.knowledge import Embedder
from autoapplier.infrastructure.auth.clock import SystemClock
from autoapplier.infrastructure.config.settings import Settings, get_settings
from autoapplier.infrastructure.db.engine import create_engine
from autoapplier.infrastructure.db.session import create_sessionmaker
from autoapplier.infrastructure.rag.chunker import TiktokenChunker
from autoapplier.infrastructure.rag.embedder import OpenAIEmbedder
from autoapplier.infrastructure.rag.parsers import DefaultDocumentParser
from autoapplier.infrastructure.storage.local_file_storage import LocalFileStorage

DATASETS = Path(__file__).parent / "datasets"
REPORTS = Path(__file__).parent / "reports"
EVAL_PROJECT = "autoapplier-evals"


def load_jsonl(name: str) -> list[dict[str, Any]]:
    path = DATASETS / name
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def eval_settings() -> Settings:
    """Settings de producción apuntando a la DB de test y al proyecto LangSmith de evals."""
    base = get_settings()
    return base.model_copy(
        update={
            "database_url": base.database_url_test,
            "langsmith_project": EVAL_PROJECT,
            "app_env": "dev",
        }
    )


@dataclass(slots=True)
class EvalStack:
    """Infraestructura real (sin HTTP) para sembrar y consultar la base de conocimiento."""

    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker
    embedder: Embedder
    clock: Clock
    storage: LocalFileStorage
    parser: DefaultDocumentParser
    chunker: TiktokenChunker

    async def dispose(self) -> None:
        await self.engine.dispose()


def build_stack(settings: Settings | None = None) -> EvalStack:
    s = settings or eval_settings()
    engine = create_engine(s.database_url)
    return EvalStack(
        settings=s,
        engine=engine,
        sessionmaker=create_sessionmaker(engine),
        embedder=OpenAIEmbedder(
            api_key=s.openai_api_key,
            model=s.openai_embedding_model,
            dimensions=s.embedding_dim,
            timeout_s=s.openai_timeout_s,
            max_retries=s.openai_max_retries,
        ),
        clock=SystemClock(),
        storage=LocalFileStorage(s.storage_dir),
        parser=DefaultDocumentParser(),
        chunker=TiktokenChunker(),
    )


def missing_openai_config(settings: Settings) -> str | None:
    """Mensaje de error si falta lo necesario para correr evals con LLM real."""
    if not settings.openai_api_key:
        return "Falta OPENAI_API_KEY (las evals usan OpenAI real)."
    if not settings.openai_chat_model:
        return "Falta OPENAI_CHAT_MODEL (modelo de la app y juez de las evals)."
    return None
