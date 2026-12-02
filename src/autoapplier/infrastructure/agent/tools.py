from typing import Any, Literal
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from autoapplier.application.use_cases.knowledge.search_knowledge import SearchKnowledge
from autoapplier.domain.value_objects.knowledge import DocumentKind
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore

SNIPPET_CHARS = 240
MAX_K = 10


async def search_user_knowledge(
    deps: AgentDeps,
    user_id: UUID,
    query: str,
    *,
    k: int = 5,
    kinds: list[DocumentKind] | None = None,
) -> list[dict[str, Any]]:
    """Búsqueda acotada al `user_id` (mismo camino que `SearchKnowledge` de B4)."""
    async with deps.sessionmaker() as session:
        use_case = SearchKnowledge(
            embedder=deps.embedder,
            vectors=PgVectorStore(
                session,
                min_score=deps.settings.min_score,
                mmr_lambda=deps.settings.mmr_lambda,
            ),
        )
        chunks = await use_case.execute(user_id, query, k=max(1, min(k, MAX_K)), kinds=kinds)
    return [
        {
            "id": str(c.id),
            "content": c.content,
            "source": c.source,
            "kind": c.kind,
            "score": c.score,
        }
        for c in chunks
    ]


def make_search_tool(deps: AgentDeps) -> BaseTool:
    @tool(response_format="content_and_artifact")
    async def search_knowledge_base(
        query: str,
        config: RunnableConfig,
        kinds: list[Literal["cv", "projects", "experience", "other"]] | None = None,
        k: int = 5,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Busca en el CV y documentos de experiencia DEL USUARIO ACTUAL. Usa consultas concretas
        (tecnología, rol, empresa, logro). Devuelve fragmentos con id y fuente."""
        # el user_id NO es parámetro: el LLM no puede pedir datos de otro usuario
        user_id = UUID(config["configurable"]["user_id"])
        results = await search_user_knowledge(
            deps,
            user_id,
            query,
            k=k,
            kinds=[DocumentKind(x) for x in kinds] if kinds else None,
        )
        if not results:
            return "Sin resultados para esa consulta.", []
        summary = "\n".join(
            f"- [{r['id']}] ({r['source']}) {r['content'][:SNIPPET_CHARS]}" for r in results
        )
        return summary, results

    return search_knowledge_base
