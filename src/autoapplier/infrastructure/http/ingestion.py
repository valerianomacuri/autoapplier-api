import logging
from uuid import UUID

from fastapi import FastAPI

from autoapplier.application.use_cases.knowledge.ingest_document import IngestDocument
from autoapplier.infrastructure.db.repositories.auth_repositories import SqlUnitOfWork
from autoapplier.infrastructure.db.repositories.knowledge_repository import (
    SqlKnowledgeDocumentRepository,
)
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore

logger = logging.getLogger(__name__)


async def run_ingestion(app: FastAPI, document_id: UUID) -> None:
    """Tarea en background: usa su propia sesión (la del request ya está cerrada)."""
    s = app.state
    try:
        async with s.sessionmaker() as session:
            await IngestDocument(
                documents=SqlKnowledgeDocumentRepository(session),
                storage=s.storage,
                parser=s.parser,
                chunker=s.chunker,
                embedder=s.embedder,
                vectors=PgVectorStore(
                    session, min_score=s.settings.min_score, mmr_lambda=s.settings.mmr_lambda
                ),
                uow=SqlUnitOfWork(session),
            ).execute(document_id)
    except Exception:
        logger.exception("ingestion task crashed", extra={"document_id": str(document_id)})
