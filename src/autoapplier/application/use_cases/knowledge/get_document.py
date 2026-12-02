from uuid import UUID

from autoapplier.domain.entities.knowledge_document import KnowledgeDocument
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)


class GetDocument:
    def __init__(self, *, documents: KnowledgeDocumentRepository):
        self._documents = documents

    async def execute(self, user_id: UUID, document_id: UUID) -> KnowledgeDocument:
        doc = await self._documents.get(user_id, document_id)
        if doc is None:
            raise NotFound("Documento no encontrado", code="DOCUMENT_NOT_FOUND")
        return doc
