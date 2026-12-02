from typing import Protocol
from uuid import UUID

from ..entities.knowledge_document import KnowledgeDocument
from ..value_objects.knowledge import DocumentStatus


class KnowledgeDocumentRepository(Protocol):
    async def add(self, doc: KnowledgeDocument) -> None: ...

    async def get(self, user_id: UUID, document_id: UUID) -> KnowledgeDocument | None: ...

    async def list_for_user(self, user_id: UUID) -> list[KnowledgeDocument]: ...

    async def delete(self, user_id: UUID, document_id: UUID) -> bool: ...

    async def set_status(
        self,
        document_id: UUID,
        status: DocumentStatus,
        *,
        error_message: str | None = None,
        chunk_count: int | None = None,
    ) -> None:
        """Uso interno de la ingesta (el id ya fue validado contra el usuario al subir)."""
        ...

    async def get_internal(self, document_id: UUID) -> KnowledgeDocument | None:
        """Sin filtro de usuario: solo para la ingesta en background."""
        ...
