from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from autoapplier.application.ports.auth import Clock
from autoapplier.application.ports.email_gateway import EmailContentGuard, GoogleCredentialsStore
from autoapplier.application.ports.knowledge import Embedder, FileStorage
from autoapplier.application.ports.mailbox_gateway import MailboxGateway
from autoapplier.application.ports.message_artifacts import MessageArtifactStore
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
    # buzón de Gmail por MCP (listar y enviar el último draft; el envío exige confirmación)
    mailbox: MailboxGateway
    credentials: GoogleCredentialsStore
    artifacts: MessageArtifactStore
    storage: FileStorage
    email_guard: EmailContentGuard
