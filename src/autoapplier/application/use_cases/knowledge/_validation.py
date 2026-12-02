import io
import re
import zipfile
from pathlib import PurePath

from autoapplier.domain.errors import FileTooLarge, UnsupportedFileType, ValidationError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MD = "text/markdown"
TXT = "text/plain"

#: extensión → (mime canónico, mimes declarados aceptados)
ALLOWED: dict[str, tuple[str, frozenset[str]]] = {
    ".pdf": (PDF, frozenset({PDF})),
    ".docx": (DOCX, frozenset({DOCX})),
    ".md": (MD, frozenset({MD, "text/x-markdown", TXT})),
    ".txt": (TXT, frozenset({TXT})),
}

_UNSAFE = re.compile(r"[^\w.\- ()]+", re.UNICODE)


def sanitize_filename(raw: str) -> str:
    """Quita rutas y caracteres peligrosos; nunca devuelve vacío."""
    name = PurePath(raw.replace("\\", "/")).name
    name = _UNSAFE.sub("_", name).strip(" .")
    return name[:200] or "documento"


def _has_valid_signature(extension: str, data: bytes) -> bool:
    if extension == ".pdf":
        return data.lstrip(b"\x00\t\r\n ")[:5] == b"%PDF-"
    if extension == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                return "word/document.xml" in zf.namelist()
        except zipfile.BadZipFile:
            return False
    # md/txt: texto UTF-8 sin bytes nulos
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def validate_upload(
    *, filename: str, declared_mime: str | None, data: bytes, max_bytes: int
) -> tuple[str, str]:
    """Devuelve (extensión, mime canónico) o lanza FileTooLarge/UnsupportedFileType."""
    if len(data) > max_bytes:
        raise FileTooLarge(
            f"El archivo supera el máximo de {max_bytes // (1024 * 1024)} MB",
            details={"maxBytes": max_bytes},
        )
    if not data:
        raise ValidationError("El archivo está vacío")
    extension = PurePath(filename.replace("\\", "/")).suffix.lower()
    allowed = ALLOWED.get(extension)
    if allowed is None:
        raise UnsupportedFileType("Solo se admiten PDF, DOCX, Markdown o texto plano")
    canonical, accepted = allowed
    mime = (declared_mime or "").split(";")[0].strip().lower()
    if mime not in accepted:
        raise UnsupportedFileType("El tipo MIME declarado no coincide con la extensión")
    if not _has_valid_signature(extension, data):
        raise UnsupportedFileType("El contenido no coincide con el tipo de archivo")
    return extension, canonical
