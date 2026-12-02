from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from autoapplier.domain.value_objects.knowledge import DocumentKind


@dataclass(frozen=True, slots=True)
class Section:
    text: str
    page: int | None = None
    heading: str | None = None


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_index: int
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)  # kind, filename, page, section


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    id: UUID
    content: str
    source: str  # "{filename}#p{page}" (o solo filename si no hay página)
    kind: str
    score: float


class RollbackUnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class Embedder(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class VectorStore(Protocol):
    async def replace_document_chunks(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        chunks: list[Chunk],
        embeddings: list[list[float]],
    ) -> None:
        """Reemplaza todos los chunks del documento (misma transacción de la sesión)."""
        ...

    async def search(
        self,
        *,
        user_id: UUID,
        query_embedding: list[float],
        k: int,
        kinds: list[DocumentKind] | None = None,
    ) -> list[RetrievedChunk]:
        """Siempre filtra por user_id. Aplica MIN_SCORE y MMR."""
        ...


class DocumentParser(Protocol):
    def parse(self, path: Path, mime_type: str) -> list[Section]:
        """Síncrono (CPU). Lanza ValidationError con mensaje legible si no hay texto."""
        ...


class Chunker(Protocol):
    def split(
        self, sections: list[Section], *, kind: DocumentKind, filename: str
    ) -> list[Chunk]: ...


class FileStorage(Protocol):
    async def save(self, *, user_id: UUID, document_id: UUID, extension: str, data: bytes) -> str:
        """Devuelve la ruta interna relativa `{user_id}/{document_id}{ext}`."""
        ...

    def resolve(self, storage_path: str) -> Path: ...

    async def delete(self, storage_path: str) -> None: ...
