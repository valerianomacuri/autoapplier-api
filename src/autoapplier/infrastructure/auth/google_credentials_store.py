import asyncio
import logging
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from autoapplier.application.ports.auth import Clock, SecretCipher
from autoapplier.domain.errors import GmailNotConnected, UpstreamError
from autoapplier.infrastructure.auth.google_oauth import TOKEN_URL
from autoapplier.infrastructure.db.repositories.auth_repositories import (
    SqlGoogleCredentialRepository,
)

logger = logging.getLogger(__name__)

EXPIRY_MARGIN_S = 60


class GoogleCredentialsStore:
    """Access tokens de Google por usuario a partir del refresh token cifrado en DB.

    Cache en memoria hasta `exp - 60 s`. `invalid_grant` borra la credencial (el usuario debe
    volver a conectar Gmail).
    """

    def __init__(
        self,
        *,
        sessionmaker: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        client_id: str,
        client_secret: str,
        clock: Clock,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._sessionmaker = sessionmaker
        self._cipher = cipher
        self._client_id = client_id
        self._client_secret = client_secret
        self._clock = clock
        self._transport = transport
        self._cache: dict[UUID, tuple[str, float]] = {}
        self._locks: dict[UUID, asyncio.Lock] = {}

    async def is_connected(self, user_id: UUID) -> bool:
        async with self._sessionmaker() as session:
            return await SqlGoogleCredentialRepository(session).get(user_id) is not None

    async def has_scope(self, user_id: UUID, scope: str) -> bool:
        async with self._sessionmaker() as session:
            credential = await SqlGoogleCredentialRepository(session).get(user_id)
        return credential is not None and scope in credential.scopes.split()

    def invalidate_access_token(self, user_id: UUID) -> None:
        self._cache.pop(user_id, None)

    async def get_access_token(self, user_id: UUID) -> str:
        if token := self._cached(user_id):
            return token
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            if token := self._cached(user_id):  # otro request lo renovó mientras esperábamos
                return token
            return await self._refresh(user_id)

    def _cached(self, user_id: UUID) -> str | None:
        entry = self._cache.get(user_id)
        if entry and self._clock.now().timestamp() < entry[1] - EXPIRY_MARGIN_S:
            return entry[0]
        return None

    async def _refresh(self, user_id: UUID) -> str:
        async with self._sessionmaker() as session:
            credential = await SqlGoogleCredentialRepository(session).get(user_id)
        if credential is None:
            raise GmailNotConnected()
        refresh_token = self._cipher.decrypt(credential.refresh_token_encrypted)

        try:
            async with httpx.AsyncClient(timeout=10, transport=self._transport) as client:
                resp = await client.post(
                    TOKEN_URL,
                    data={
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    },
                )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                "No se pudo contactar a Google", details={"retryable": True}
            ) from exc

        body = _json(resp)
        if resp.status_code == 200 and body.get("access_token"):
            expires_in = int(body.get("expires_in", 3600))
            self._cache[user_id] = (
                body["access_token"],
                self._clock.now().timestamp() + expires_in,
            )
            return body["access_token"]
        if resp.status_code in (400, 401) and body.get("error") == "invalid_grant":
            await self._drop_credential(user_id)
            raise GmailNotConnected()
        logger.warning("google token refresh falló", extra={"status": resp.status_code})
        raise UpstreamError(
            "Google no pudo renovar el acceso",
            details={"retryable": resp.status_code >= 500 or resp.status_code == 429},
        )

    async def _drop_credential(self, user_id: UUID) -> None:
        self._cache.pop(user_id, None)
        async with self._sessionmaker() as session:
            await SqlGoogleCredentialRepository(session).delete(user_id)
            await session.commit()


def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
