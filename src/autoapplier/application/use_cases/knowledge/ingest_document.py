import asyncio
import logging
from uuid import UUID

from autoapplier.application.ports.knowledge import (
    Chunker,
    DocumentParser,
    Embedder,
    FileStorage,
    RollbackUnitOfWork,
    VectorStore,
)
from autoapplier.domain.errors import DomainError, ValidationError
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)
from autoapplier.domain.value_objects.knowledge import DocumentStatus

logger = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 64
GENERIC_FAILURE = "No se pudo procesar el documento"


class IngestDocument:
    """parse → chunk → embed (lotes de 64) → replace chunks. Nunca lanza: marca `failed`."""

    def __init__(
        self,
        *,
        documents: KnowledgeDocumentRepository,
        storage: FileStorage,
        parser: DocumentParser,
        chunker: Chunker,
        embedder: Embedder,
        vectors: VectorStore,
        uow: RollbackUnitOfWork,
    ):
        self._documents = documents
        self._storage = storage
        self._parser = parser
        self._chunker = chunker
        self._embedder = embedder
        self._vectors = vectors
        self._uow = uow

    async def execute(self, document_id: UUID) -> None:
        doc = await self._documents.get_internal(document_id)
        if doc is None or doc.status is not DocumentStatus.PENDING:
            return
        await self._documents.set_status(document_id, DocumentStatus.PROCESSING)
        await self._uow.commit()
        try:
            path = self._storage.resolve(doc.storage_path)
            sections = await asyncio.to_thread(self._parser.parse, path, doc.mime_type)
            chunks = self._chunker.split(sections, kind=doc.kind, filename=doc.filename)
            if not chunks:
                raise ValidationError("El documento no contiene texto utilizable")
            embeddings: list[list[float]] = []
            for i in range(0, len(chunks), EMBED_BATCH_SIZE):
                batch = [c.content for c in chunks[i : i + EMBED_BATCH_SIZE]]
                embeddings.extend(await self._embedder.embed_documents(batch))
            await self._vectors.replace_document_chunks(
                user_id=doc.user_id, document_id=doc.id, chunks=chunks, embeddings=embeddings
            )
            await self._documents.set_status(
                document_id, DocumentStatus.READY, chunk_count=len(chunks)
            )
            await self._uow.commit()
        except Exception as exc:
            await self._uow.rollback()
            message = exc.message if isinstance(exc, DomainError) else GENERIC_FAILURE
            if not isinstance(exc, DomainError):
                logger.exception("document ingestion failed", extra={"document_id": str(doc.id)})
            await self._documents.set_status(
                document_id, DocumentStatus.FAILED, error_message=message, chunk_count=0
            )
            await self._uow.commit()
