from datetime import timedelta
from uuid import uuid4

from autoapplier.application.dto.auth import SessionResult, UserView
from autoapplier.application.ports.auth import Clock, TokenService, UnitOfWork
from autoapplier.domain.entities.user import RefreshToken
from autoapplier.domain.errors import Unauthenticated
from autoapplier.domain.repositories.user_repository import (
    GoogleCredentialRepository,
    RefreshTokenRepository,
    UserRepository,
)


class RefreshSession:
    def __init__(
        self,
        *,
        users: UserRepository,
        refresh_tokens: RefreshTokenRepository,
        credentials: GoogleCredentialRepository,
        tokens: TokenService,
        clock: Clock,
        uow: UnitOfWork,
        refresh_ttl_days: int,
    ):
        self._users = users
        self._refresh_tokens = refresh_tokens
        self._credentials = credentials
        self._tokens = tokens
        self._clock = clock
        self._uow = uow
        self._refresh_ttl_days = refresh_ttl_days

    async def execute(self, raw_refresh_token: str | None) -> SessionResult:
        if not raw_refresh_token:
            raise Unauthenticated()
        now = self._clock.now()
        current = await self._refresh_tokens.get_by_hash(
            self._tokens.hash_refresh_token(raw_refresh_token)
        )
        if current is None:
            raise Unauthenticated()

        if current.revoked_at is not None:
            # Reutilización de un refresh ya rotado/revocado: se invalida toda la sesión.
            await self._refresh_tokens.revoke_all_for_user(current.user_id)
            await self._uow.commit()
            raise Unauthenticated("Sesión inválida")

        if current.expires_at <= now:
            raise Unauthenticated("Sesión expirada")

        user = await self._users.get_by_id(current.user_id)
        if user is None or not user.is_active:
            raise Unauthenticated()

        new_raw = self._tokens.new_refresh_token()
        new_token = RefreshToken(
            id=uuid4(),
            user_id=user.id,
            token_hash=self._tokens.hash_refresh_token(new_raw),
            expires_at=now + timedelta(days=self._refresh_ttl_days),
            created_at=now,
        )
        await self._refresh_tokens.add(new_token)
        await self._refresh_tokens.revoke(current.id, replaced_by=new_token.id)
        await self._uow.commit()

        access, expires_in = self._tokens.create_access_token(user)
        connected = await self._credentials.get(user.id) is not None
        return SessionResult(
            refresh_token=new_raw,
            access_token=access,
            expires_in=expires_in,
            user_view=UserView(user=user, gmail_connected=connected),
        )
