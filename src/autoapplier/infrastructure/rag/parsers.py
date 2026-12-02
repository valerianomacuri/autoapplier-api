import re
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from autoapplier.application.ports.knowledge import Section
from autoapplier.domain.errors import ValidationError

_PDF = "application/pdf"
_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def _parse_pdf(path: Path) -> list[Section]:
    reader = PdfReader(str(path))
    sections = [
        Section(text=text, page=number)
        for number, page in enumerate(reader.pages, start=1)
        if (text := (page.extract_text() or "").strip())
    ]
    if not sections:
        raise ValidationError("PDF escaneado sin texto")
    return sections


def _parse_docx(path: Path) -> list[Section]:
    sections: list[Section] = []
    heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            sections.append(Section(text=text, heading=heading))
        buffer.clear()

    for paragraph in DocxDocument(str(path)).paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style is not None else "") or ""
        if style.startswith("Heading"):
            flush()
            heading = text
        else:
            buffer.append(text)
    flush()
    if not sections:
        raise ValidationError("El documento no contiene texto")
    return sections


def _parse_markdown(path: Path) -> list[Section]:
    sections: list[Section] = []
    heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            sections.append(Section(text=text, heading=heading))
        buffer.clear()

    for line in path.read_text(encoding="utf-8").splitlines():
        match = _HEADING.match(line)
        if match:
            flush()
            heading = match.group(2)
        else:
            buffer.append(line)
    flush()
    if not sections:
        raise ValidationError("El documento no contiene texto")
    return sections


class DefaultDocumentParser:
    def parse(self, path: Path, mime_type: str) -> list[Section]:
        if mime_type == _PDF:
            return _parse_pdf(path)
        if mime_type == _DOCX:
            return _parse_docx(path)
        return _parse_markdown(path)
