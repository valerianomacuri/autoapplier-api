from uuid import UUID

from autoapplier.domain.entities.knowledge_document import KnowledgeDocument
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)


class ListDocuments:
    def __init__(self, *, documents: KnowledgeDocumentRepository):
        self._documents = documents

    async def execute(self, user_id: UUID) -> list[KnowledgeDocument]:
        return await self._documents.list_for_user(user_id)
