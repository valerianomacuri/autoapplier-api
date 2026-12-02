from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from autoapplier.application.ports.auth import Clock
from autoapplier.application.ports.knowledge import Embedder
from autoapplier.infrastructure.agent.guardrails.moderation import Moderator
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.llm.factory import LlmProvider


@dataclass(frozen=True, slots=True)
class AgentDeps:
    """Dependencias de los nodos (el grafo se compila una sola vez con estas instancias)."""

    llm: LlmProvider
    sessionmaker: async_sessionmaker[AsyncSession]
    embedder: Embedder
    clock: Clock
    settings: Settings
    moderator: Moderator
