from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

DEFAULT_CONVERSATION_TITLE = "Nueva conversación"


@dataclass(slots=True)
class Conversation:
    """`id` es también el `thread_id` de LangGraph. Los mensajes viven en el checkpointer."""

    id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
