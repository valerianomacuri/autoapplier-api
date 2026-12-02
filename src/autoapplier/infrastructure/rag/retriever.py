from uuid import UUID

from langchain_core.callbacks import AsyncCallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from autoapplier.application.use_cases.knowledge.search_knowledge import SearchKnowledge
from autoapplier.domain.value_objects.knowledge import DocumentKind


class KnowledgeRetriever(BaseRetriever):
    """Retriever de LangChain sobre `SearchKnowledge` (mismo camino que producción)."""

    search: SearchKnowledge
    user_id: UUID
    k: int = 5
    kinds: list[DocumentKind] | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def _get_relevant_documents(self, query: str, *, run_manager) -> list[Document]:
        raise NotImplementedError("KnowledgeRetriever es solo async (usa ainvoke)")

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[Document]:
        results = await self.search.execute(self.user_id, query, k=self.k, kinds=self.kinds)
        return [
            Document(
                page_content=r.content,
                metadata={"id": str(r.id), "source": r.source, "kind": r.kind, "score": r.score},
            )
            for r in results
        ]
