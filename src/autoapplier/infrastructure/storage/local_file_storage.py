import asyncio
from pathlib import Path
from uuid import UUID

from autoapplier.domain.errors import ValidationError


class LocalFileStorage:
    """Guarda archivos como `{user_id}/{document_id}{ext}` bajo `base_dir`."""

    def __init__(self, base_dir: str | Path):
        self._base = Path(base_dir).resolve()

    async def save(self, *, user_id: UUID, document_id: UUID, extension: str, data: bytes) -> str:
        relative = f"{user_id}/{document_id}{extension}"
        target = self.resolve(relative)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)
        return relative

    def resolve(self, storage_path: str) -> Path:
        target = (self._base / storage_path).resolve()
        if not target.is_relative_to(self._base):
            raise ValidationError("Ruta de almacenamiento inválida")
        return target

    async def delete(self, storage_path: str) -> None:
        target = self.resolve(storage_path)
        await asyncio.to_thread(target.unlink, True)
