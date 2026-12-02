from uuid import UUID, uuid4

from autoapplier.application.ports.auth import Clock, UnitOfWork
from autoapplier.application.ports.knowledge import FileStorage
from autoapplier.application.use_cases.knowledge._validation import (
    sanitize_filename,
    validate_upload,
)
from autoapplier.domain.entities.knowledge_document import KnowledgeDocument
from autoapplier.domain.repositories.knowledge_document_repository import (
    KnowledgeDocumentRepository,
)
from autoapplier.domain.value_objects.knowledge import DocumentKind, DocumentStatus


class UploadDocument:
    def __init__(
        self,
        *,
        documents: KnowledgeDocumentRepository,
        storage: FileStorage,
        clock: Clock,
        uow: UnitOfWork,
        max_upload_bytes: int,
    ):
        self._documents = documents
        self._storage = storage
        self._clock = clock
        self._uow = uow
        self._max = max_upload_bytes

    async def execute(
        self,
        user_id: UUID,
        *,
        filename: str,
        declared_mime: str | None,
        kind: DocumentKind,
        data: bytes,
    ) -> KnowledgeDocument:
        safe_name = sanitize_filename(filename)
        extension, mime = validate_upload(
            filename=safe_name, declared_mime=declared_mime, data=data, max_bytes=self._max
        )
        document_id = uuid4()
        path = await self._storage.save(
            user_id=user_id, document_id=document_id, extension=extension, data=data
        )
        doc = KnowledgeDocument(
            id=document_id,
            user_id=user_id,
            filename=safe_name,
            mime_type=mime,
            kind=kind,
            size_bytes=len(data),
            storage_path=path,
            status=DocumentStatus.PENDING,
            error_message=None,
            chunk_count=0,
            created_at=self._clock.now(),
        )
        try:
            await self._documents.add(doc)
            await self._uow.commit()
        except Exception:
            await self._storage.delete(path)
            raise
        return doc
