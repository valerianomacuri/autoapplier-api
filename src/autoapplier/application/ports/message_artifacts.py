from typing import Any, Protocol
from uuid import UUID

# `{message_id: {"emailDraft": {...}, "emailSent": {...}}}` (los que existan)
StoredArtifacts = dict[str, dict[str, dict[str, Any]]]


class MessageArtifactStore(Protocol):
    """Artifacts mutables de un mensaje del asistente (borrador editado, marca de envío).

    Viven FUERA del grafo: escribirlos no crea checkpoints ni toca el interrupt pendiente.
    Cada clave se escribe con una sola operación (sin leer-modificar-escribir).
    """

    async def save_draft(
        self, user_id: UUID, conversation_id: UUID, message_id: str, draft: dict[str, Any]
    ) -> None: ...

    async def save_sent(
        self, user_id: UUID, conversation_id: UUID, message_id: str, sent: dict[str, Any]
    ) -> None:
        """`sent = {at, gmailMessageId, draft: {to, subject, body}}` (instantánea enviada)."""
        ...

    async def get_for_message(
        self, user_id: UUID, conversation_id: UUID, message_id: str
    ) -> dict[str, dict[str, Any]]: ...

    async def list_for_conversation(
        self, user_id: UUID, conversation_id: UUID
    ) -> StoredArtifacts: ...

    async def delete_for_conversation(self, user_id: UUID, conversation_id: UUID) -> None: ...
