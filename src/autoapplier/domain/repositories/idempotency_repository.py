from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


class IdempotencyRepository(Protocol):
    async def purge_older_than(self, cutoff: datetime) -> None: ...

    async def reserve(self, user_id: UUID, key: str, now: datetime) -> bool:
        """Crea la fila `(user_id, key)` sin respuesta. False si ya existía."""
        ...

    async def get_response(self, user_id: UUID, key: str) -> dict[str, Any] | None:
        """Respuesta guardada; None si no hay fila o sigue en curso."""
        ...

    async def complete(self, user_id: UUID, key: str, response: dict[str, Any]) -> None: ...

    async def release(self, user_id: UUID, key: str) -> None: ...
