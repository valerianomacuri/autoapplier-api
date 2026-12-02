from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.knowledge_document import KnowledgeDocument
from autoapplier.domain.value_objects.knowledge import DocumentKind, DocumentStatus
from autoapplier.infrastructure.db.models.knowledge import KnowledgeDocumentModel


def _to_entity(m: KnowledgeDocumentModel) -> KnowledgeDocument:
    return KnowledgeDocument(
        id=m.id,
        user_id=m.user_id,
        filename=m.filename,
        mime_type=m.mime_type,
        kind=DocumentKind(m.kind),
        size_bytes=m.size_bytes,
        storage_path=m.storage_path,
        status=DocumentStatus(m.status),
        error_message=m.error_message,
        chunk_count=m.chunk_count,
        created_at=m.created_at,
    )


class SqlKnowledgeDocumentRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, doc: KnowledgeDocument) -> None:
        self._s.add(
            KnowledgeDocumentModel(
                id=doc.id,
                user_id=doc.user_id,
                filename=doc.filename,
                mime_type=doc.mime_type,
                kind=doc.kind.value,
                size_bytes=doc.size_bytes,
                storage_path=doc.storage_path,
                status=doc.status.value,
                error_message=doc.error_message,
                chunk_count=doc.chunk_count,
                created_at=doc.created_at,
            )
        )
        await self._s.flush()

    async def get(self, user_id: UUID, document_id: UUID) -> KnowledgeDocument | None:
        m = (
            await self._s.execute(
                select(KnowledgeDocumentModel).where(
                    KnowledgeDocumentModel.id == document_id,
                    KnowledgeDocumentModel.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def get_internal(self, document_id: UUID) -> KnowledgeDocument | None:
        m = (
            await self._s.execute(
                select(KnowledgeDocumentModel).where(KnowledgeDocumentModel.id == document_id)
            )
        ).scalar_one_or_none()
        return _to_entity(m) if m else None

    async def list_for_user(self, user_id: UUID) -> list[KnowledgeDocument]:
        rows = (
            (
                await self._s.execute(
                    select(KnowledgeDocumentModel)
                    .where(KnowledgeDocumentModel.user_id == user_id)
                    .order_by(KnowledgeDocumentModel.created_at.desc(), KnowledgeDocumentModel.id)
                )
            )
            .scalars()
            .all()
        )
        return [_to_entity(m) for m in rows]

    async def delete(self, user_id: UUID, document_id: UUID) -> bool:
        result = await self._s.execute(
            delete(KnowledgeDocumentModel).where(
                KnowledgeDocumentModel.id == document_id,
                KnowledgeDocumentModel.user_id == user_id,
            )
        )
        return result.rowcount > 0

    async def set_status(
        self,
        document_id: UUID,
        status: DocumentStatus,
        *,
        error_message: str | None = None,
        chunk_count: int | None = None,
    ) -> None:
        values: dict[str, object] = {"status": status.value, "error_message": error_message}
        if chunk_count is not None:
            values["chunk_count"] = chunk_count
        await self._s.execute(
            update(KnowledgeDocumentModel)
            .where(KnowledgeDocumentModel.id == document_id)
            .values(**values)
        )
