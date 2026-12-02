from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ..value_objects.knowledge import DocumentKind, DocumentStatus


@dataclass(slots=True)
class KnowledgeDocument:
    id: UUID
    user_id: UUID
    filename: str
    mime_type: str
    kind: DocumentKind
    size_bytes: int
    storage_path: str  # ruta interna: nunca se expone por la API
    status: DocumentStatus
    error_message: str | None
    chunk_count: int
    created_at: datetime
