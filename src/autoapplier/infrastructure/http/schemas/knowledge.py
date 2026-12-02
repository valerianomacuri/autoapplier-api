from datetime import datetime
from typing import Literal
from uuid import UUID

from autoapplier.domain.entities.knowledge_document import KnowledgeDocument
from autoapplier.infrastructure.http.schemas.auth import CamelModel


class KnowledgeDocumentOut(CamelModel):
    id: UUID
    filename: str
    mime_type: str
    kind: Literal["cv", "projects", "experience", "other"]
    size_bytes: int
    status: Literal["pending", "processing", "ready", "failed"]
    error_message: str | None
    chunk_count: int
    created_at: datetime

    @classmethod
    def from_domain(cls, d: KnowledgeDocument) -> "KnowledgeDocumentOut":
        return cls(
            id=d.id,
            filename=d.filename,
            mime_type=d.mime_type,
            kind=d.kind.value,
            size_bytes=d.size_bytes,
            status=d.status.value,
            error_message=d.error_message,
            chunk_count=d.chunk_count,
            created_at=d.created_at,
        )
