from langchain_text_splitters import RecursiveCharacterTextSplitter

from autoapplier.application.ports.knowledge import Chunk, Section
from autoapplier.domain.value_objects.knowledge import DocumentKind

SEPARATOR = chr(0x203A)  # separador de la spec 06-rag.md


class TiktokenChunker:
    """Chunks de ~500 tokens (solape 80) prefijados con contexto: `[kind] filename, sección`."""

    def __init__(self, *, chunk_size: int = 500, chunk_overlap: int = 80):
        self._splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap
        )

    def split(self, sections: list[Section], *, kind: DocumentKind, filename: str) -> list[Chunk]:
        chunks: list[Chunk] = []
        for section in sections:
            label = section.heading or (f"p{section.page}" if section.page else None)
            prefix = (
                f"[{kind.value}] {filename}" + (f" {SEPARATOR} {label}" if label else "") + "\n"
            )
            for piece in self._splitter.split_text(section.text):
                if not piece.strip():
                    continue
                chunks.append(
                    Chunk(
                        chunk_index=len(chunks),
                        content=prefix + piece,
                        metadata={
                            "kind": kind.value,
                            "filename": filename,
                            "page": section.page,
                            "section": section.heading,
                        },
                    )
                )
        return chunks
