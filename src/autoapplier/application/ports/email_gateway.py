from typing import Protocol
from uuid import UUID

from autoapplier.domain.entities.email import (
    DraftResult,
    GatewayCapabilities,
    OutgoingEmail,
    SentResult,
)


class EmailGateway(Protocol):
    async def capabilities(self, user_id: UUID) -> GatewayCapabilities: ...

    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult:
        """Lanza `GoogleTokenRejected` ante 401, `UpstreamError` en otros fallos."""
        ...

    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult:
        """Sin reintentos automáticos tras llegar al servidor (riesgo de doble envío)."""
        ...


class GoogleCredentialsStore(Protocol):
    async def is_connected(self, user_id: UUID) -> bool: ...

    async def get_access_token(self, user_id: UUID) -> str:
        """Lanza `GmailNotConnected` si no hay credencial o Google responde `invalid_grant`."""
        ...

    async def has_scope(self, user_id: UUID, scope: str) -> bool:
        """True si el usuario concedió `scope` al conectar Gmail."""
        ...

    def invalidate_access_token(self, user_id: UUID) -> None:
        """Descarta el access token en caché (p. ej. tras un 401)."""
        ...


class EmailContentGuard(Protocol):
    def check(self, *, subject: str, body: str) -> list[str]:
        """Guardrail de salida: lista de problemas (vacía si el contenido es aceptable)."""
        ...
