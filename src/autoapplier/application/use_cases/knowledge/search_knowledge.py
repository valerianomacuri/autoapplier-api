from uuid import UUID

from autoapplier.application.ports.knowledge import Embedder, RetrievedChunk, VectorStore
from autoapplier.domain.value_objects.knowledge import DocumentKind


class SearchKnowledge:
    """Embebe la consulta y busca en los chunks del usuario (solo documentos `ready`)."""

    def __init__(self, *, embedder: Embedder, vectors: VectorStore):
        self._embedder = embedder
        self._vectors = vectors

    async def execute(
        self,
        user_id: UUID,
        query: str,
        *,
        k: int = 5,
        kinds: list[DocumentKind] | None = None,
    ) -> list[RetrievedChunk]:
        if not query.strip():
            return []
        embedding = await self._embedder.embed_query(query)
        return await self._vectors.search(
            user_id=user_id, query_embedding=embedding, k=k, kinds=kinds
        )
