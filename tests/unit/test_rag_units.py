import pytest
from tests.file_factories import make_blank_pdf, make_docx, make_pdf

from autoapplier.application.ports.knowledge import Section
from autoapplier.application.use_cases.knowledge._validation import (
    sanitize_filename,
    validate_upload,
)
from autoapplier.domain.errors import FileTooLarge, UnsupportedFileType, ValidationError
from autoapplier.domain.value_objects.knowledge import DocumentKind
from autoapplier.infrastructure.rag.chunker import SEPARATOR, TiktokenChunker
from autoapplier.infrastructure.rag.mmr import mmr_select
from autoapplier.infrastructure.rag.parsers import DefaultDocumentParser

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX = 10 * 1024 * 1024


def test_chunker_prefixes_context_and_metadata():
    chunks = TiktokenChunker().split(
        [Section(text="Trabajé con FastAPI", page=2, heading=None)],
        kind=DocumentKind.CV,
        filename="cv.pdf",
    )
    assert len(chunks) == 1
    assert chunks[0].content.startswith(f"[cv] cv.pdf {SEPARATOR} p2\n")
    assert chunks[0].metadata == {"kind": "cv", "filename": "cv.pdf", "page": 2, "section": None}


def test_chunker_splits_long_text_with_sequential_indexes():
    text = " ".join(f"palabra{i}" for i in range(2000))
    chunks = TiktokenChunker().split(
        [Section(text=text, heading="Experiencia")], kind=DocumentKind.OTHER, filename="x.md"
    )
    assert len(chunks) > 1
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.content.startswith(f"[other] x.md {SEPARATOR} Experiencia\n") for c in chunks)


def test_parse_pdf_per_page(tmp_path):
    path = tmp_path / "a.pdf"
    path.write_bytes(make_pdf(["primera pagina", "segunda pagina"]))
    sections = DefaultDocumentParser().parse(path, "application/pdf")
    assert [(s.page, s.text) for s in sections] == [(1, "primera pagina"), (2, "segunda pagina")]


def test_parse_pdf_without_text_fails(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(make_blank_pdf())
    with pytest.raises(ValidationError, match="PDF escaneado sin texto"):
        DefaultDocumentParser().parse(path, "application/pdf")


def test_parse_docx_uses_headings(tmp_path):
    path = tmp_path / "a.docx"
    path.write_bytes(
        make_docx(
            [("heading", "Experiencia"), ("p", "Acme"), ("heading", "Estudios"), ("p", "UNI")]
        )
    )
    sections = DefaultDocumentParser().parse(path, DOCX)
    assert [(s.heading, s.text) for s in sections] == [("Experiencia", "Acme"), ("Estudios", "UNI")]


def test_parse_markdown_by_headings(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("intro\n# Uno\ntexto uno\n## Dos\ntexto dos\n", encoding="utf-8")
    sections = DefaultDocumentParser().parse(path, "text/markdown")
    assert [(s.heading, s.text) for s in sections] == [
        (None, "intro"),
        ("Uno", "texto uno"),
        ("Dos", "texto dos"),
    ]


def test_mmr_prefers_diverse_results():
    # 0 y 1 son casi idénticos; 2 es distinto y un poco menos relevante
    vectors = [[1.0, 0.0], [0.99, 0.01], [0.0, 1.0]]
    relevance = [0.9, 0.89, 0.8]
    assert mmr_select(relevance, vectors, k=2, lambda_mult=0.5) == [0, 2]
    assert mmr_select(relevance, vectors, k=2, lambda_mult=1.0) == [0, 1]
    assert mmr_select([], [], k=3) == []


def test_validate_upload_ok():
    assert validate_upload(
        filename="cv.pdf", declared_mime="application/pdf", data=make_pdf(["x"]), max_bytes=MAX
    ) == (".pdf", "application/pdf")
    assert validate_upload(
        filename="n.md", declared_mime="text/x-markdown", data=b"# hola", max_bytes=MAX
    ) == (".md", "text/markdown")
    assert validate_upload(
        filename="a.docx", declared_mime=DOCX, data=make_docx([("p", "hola")]), max_bytes=MAX
    ) == (".docx", DOCX)


@pytest.mark.parametrize(
    ("filename", "mime", "data", "error"),
    [
        ("a.exe", "application/octet-stream", b"MZ", UnsupportedFileType),
        ("a.pdf", "text/plain", b"%PDF-1.4", UnsupportedFileType),
        ("a.pdf", "application/pdf", b"no es pdf", UnsupportedFileType),
        ("a.docx", DOCX, b"PK-no-es-zip", UnsupportedFileType),
        ("a.txt", "text/plain", b"\x00\x01\x02", UnsupportedFileType),
        ("a.txt", "text/plain", b"", ValidationError),
        ("a.pdf", "application/pdf", b"%PDF-" + b"0" * 100, FileTooLarge),
    ],
)
def test_validate_upload_rejects(filename, mime, data, error):
    max_bytes = 50 if error is FileTooLarge else MAX
    with pytest.raises(error):
        validate_upload(filename=filename, declared_mime=mime, data=data, max_bytes=max_bytes)


def test_sanitize_filename():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\x\\mi cv?.pdf") == "mi cv_.pdf"
    assert sanitize_filename("...") == "documento"
