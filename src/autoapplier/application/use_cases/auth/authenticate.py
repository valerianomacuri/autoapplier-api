from autoapplier.application.dto.auth import UserView
from autoapplier.application.ports.auth import TokenService
from autoapplier.domain.errors import Unauthenticated
from autoapplier.domain.repositories.user_repository import (
    GoogleCredentialRepository,
    UserRepository,
)


class AuthenticateAccessToken:
    """Valida el access token y relee el usuario de DB (el rol del claim es solo informativo)."""

    def __init__(
        self,
        *,
        users: UserRepository,
        credentials: GoogleCredentialRepository,
        tokens: TokenService,
    ):
        self._users = users
        self._credentials = credentials
        self._tokens = tokens

    async def execute(self, access_token: str) -> UserView:
        claims = self._tokens.decode_access_token(access_token)
        user = await self._users.get_by_id(claims.user_id)
        if user is None or not user.is_active:
            raise Unauthenticated()
        connected = await self._credentials.get(user.id) is not None
        return UserView(user=user, gmail_connected=connected)
