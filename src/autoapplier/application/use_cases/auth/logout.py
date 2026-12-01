from autoapplier.application.ports.auth import TokenService, UnitOfWork
from autoapplier.domain.repositories.user_repository import RefreshTokenRepository


class Logout:
    def __init__(
        self, *, refresh_tokens: RefreshTokenRepository, tokens: TokenService, uow: UnitOfWork
    ):
        self._refresh_tokens = refresh_tokens
        self._tokens = tokens
        self._uow = uow

    async def execute(self, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token:
            return
        token = await self._refresh_tokens.get_by_hash(
            self._tokens.hash_refresh_token(raw_refresh_token)
        )
        if token is not None and token.revoked_at is None:
            await self._refresh_tokens.revoke(token.id)
            await self._uow.commit()
