from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from autoapplier.domain.entities.user import User


class Clock(Protocol):
    def now(self) -> datetime: ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: UUID
    email: str
    role: str
    jti: str


class TokenService(Protocol):
    def create_access_token(self, user: User) -> tuple[str, int]:
        """Devuelve (jwt, expires_in_segundos)."""
        ...

    def decode_access_token(self, token: str) -> AccessClaims:
        """Lanza TokenExpired o Unauthenticated."""
        ...

    def new_refresh_token(self) -> str: ...

    def hash_refresh_token(self, raw: str) -> str: ...


class SecretCipher(Protocol):
    def encrypt(self, plaintext: str) -> str: ...

    def decrypt(self, ciphertext: str) -> str: ...


@dataclass(frozen=True, slots=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str
    avatar_url: str | None
    refresh_token: str | None
    scopes: str


class GoogleIdentityProvider(Protocol):
    def build_authorization_url(
        self, *, state: str, code_challenge: str, force_consent: bool
    ) -> str: ...

    async def exchange_code(self, *, code: str, code_verifier: str) -> GoogleIdentity:
        """Canjea el code, verifica el id_token (aud, iss, exp). Lanza Unauthenticated."""
        ...
