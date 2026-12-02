from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.application.ports.knowledge import Chunk, RetrievedChunk
from autoapplier.domain.value_objects.knowledge import DocumentKind
from autoapplier.infrastructure.db.models.knowledge import DocumentChunkModel
from autoapplier.infrastructure.rag.mmr import mmr_select


class PgVectorStore:
    """Almacén sobre `document_chunks`. Toda búsqueda filtra por `user_id` en SQL."""

    def __init__(self, session: AsyncSession, *, min_score: float = 0.25, mmr_lambda: float = 0.7):
        self._s = session
        self._min_score = min_score
        self._mmr_lambda = mmr_lambda

    async def replace_document_chunks(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        chunks: list[Chunk],
        embeddings: list[list[float]],
    ) -> None:
        await self._s.execute(
            delete(DocumentChunkModel).where(
                DocumentChunkModel.document_id == document_id,
                DocumentChunkModel.user_id == user_id,
            )
        )
        self._s.add_all(
            DocumentChunkModel(
                id=uuid4(),
                document_id=document_id,
                user_id=user_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                embedding=embedding,
                chunk_metadata=chunk.metadata,
            )
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        )
        await self._s.flush()

    async def search(
        self,
        *,
        user_id: UUID,
        query_embedding: list[float],
        k: int,
        kinds: list[DocumentKind] | None = None,
    ) -> list[RetrievedChunk]:
        distance = DocumentChunkModel.embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                DocumentChunkModel.id,
                DocumentChunkModel.content,
                DocumentChunkModel.chunk_metadata,
                DocumentChunkModel.embedding,
                (1 - distance).label("score"),
            )
            .where(DocumentChunkModel.user_id == user_id)
            .order_by(distance)
            .limit(k * 3)
        )
        if kinds:
            stmt = stmt.where(
                DocumentChunkModel.chunk_metadata["kind"].astext.in_([x.value for x in kinds])
            )
        rows = [r for r in (await self._s.execute(stmt)).all() if r.score >= self._min_score]
        if not rows:
            return []
        chosen = mmr_select(
            [float(r.score) for r in rows],
            [[float(x) for x in r.embedding] for r in rows],
            k,
            self._mmr_lambda,
        )
        selected = sorted((rows[i] for i in chosen), key=lambda r: r.score, reverse=True)
        return [
            RetrievedChunk(
                id=r.id,
                content=r.content,
                source=_source(r.chunk_metadata),
                kind=r.chunk_metadata.get("kind", "other"),
                score=float(r.score),
            )
            for r in selected
        ]


def _source(metadata: dict) -> str:
    filename = metadata.get("filename", "")
    page = metadata.get("page")
    return f"{filename}#p{page}" if page else filename
