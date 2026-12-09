from typing import Any
from uuid import UUID

from langgraph.store.postgres.aio import AsyncPostgresStore

from autoapplier.application.ports.message_artifacts import StoredArtifacts
from autoapplier.domain.errors import UpstreamError

DRAFT_KEY = "emailDraft"
SENT_KEY = "emailSent"
_PAGE = 100


class StoreMessageArtifacts:
    """`MessageArtifactStore` sobre el LangGraph Store de Postgres.

    Namespace `(user_id, conversation_id, message_id)`; una clave por tipo de artifact. Si la DB
    no estaba disponible al arrancar, `store` es `None` y toda operación falla con 502."""

    def __init__(self, store: AsyncPostgresStore | None):
        self._store = store

    def _require(self) -> AsyncPostgresStore:
        if self._store is None:
            raise UpstreamError("El almacén de artifacts no está disponible")
        return self._store

    @staticmethod
    def _ns(user_id: UUID, conversation_id: UUID, message_id: str | None = None) -> tuple[str, ...]:
        base = (str(user_id), str(conversation_id))
        return base if message_id is None else (*base, message_id)

    async def save_draft(
        self, user_id: UUID, conversation_id: UUID, message_id: str, draft: dict[str, Any]
    ) -> None:
        await self._require().aput(self._ns(user_id, conversation_id, message_id), DRAFT_KEY, draft)

    async def save_sent(
        self, user_id: UUID, conversation_id: UUID, message_id: str, sent: dict[str, Any]
    ) -> None:
        await self._require().aput(self._ns(user_id, conversation_id, message_id), SENT_KEY, sent)

    async def get_for_message(
        self, user_id: UUID, conversation_id: UUID, message_id: str
    ) -> dict[str, dict[str, Any]]:
        stored = await self._search(self._ns(user_id, conversation_id, message_id))
        return stored.get(message_id, {})

    async def list_for_conversation(self, user_id: UUID, conversation_id: UUID) -> StoredArtifacts:
        return await self._search(self._ns(user_id, conversation_id))

    async def delete_for_conversation(self, user_id: UUID, conversation_id: UUID) -> None:
        store = self._require()
        prefix = self._ns(user_id, conversation_id)
        # el Store no borra por prefijo: se listan los items y se borran uno a uno. El offset no
        # avanza porque cada vuelta elimina lo que acaba de leer.
        while items := await store.asearch(prefix, limit=_PAGE):
            for item in items:
                await store.adelete(item.namespace, item.key)

    async def _search(self, prefix: tuple[str, ...]) -> StoredArtifacts:
        store = self._require()
        result: StoredArtifacts = {}
        offset = 0
        while page := await store.asearch(prefix, limit=_PAGE, offset=offset):
            for item in page:
                message_id = item.namespace[2]
                result.setdefault(message_id, {})[item.key] = item.value
            if len(page) < _PAGE:
                break
            offset += _PAGE
        return result
