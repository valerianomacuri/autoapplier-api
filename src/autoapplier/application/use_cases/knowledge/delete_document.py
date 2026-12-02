from uuid import UUID

from autoapplier.application.ports.auth import UnitOfWork
from autoapplier.application.ports.knowledge import FileStorage
from autoapplier.domain.errors import NotFound
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)


class DeleteDocument:
    """Borra la fila (los chunks caen por ON DELETE CASCADE) y el archivo."""

    def __init__(
        self, *, documents: KnowledgeDocumentRepository, storage: FileStorage, uow: UnitOfWork
    ):
        self._documents = documents
        self._storage = storage
        self._uow = uow

    async def execute(self, user_id: UUID, document_id: UUID) -> None:
        doc = await self._documents.get(user_id, document_id)
        if doc is None:
            raise NotFound("Documento no encontrado", code="DOCUMENT_NOT_FOUND")
        await self._documents.delete(user_id, document_id)
        await self._uow.commit()
        await self._storage.delete(doc.storage_path)
