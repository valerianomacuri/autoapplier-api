from datetime import timedelta
from uuid import uuid4

from autoapplier.application.dto.auth import LoginResult
from autoapplier.application.ports.auth import (
    Clock,
    GoogleIdentityProvider,
    SecretCipher,
    TokenService,
    UnitOfWork,
)
from autoapplier.domain.entities.user import GoogleCredential, RefreshToken, User
from autoapplier.domain.errors import Forbidden
from autoapplier.domain.repositories.user_repository import (
    GoogleCredentialRepository,
    RefreshTokenRepository,
    UserRepository,
)
from autoapplier.domain.value_objects.role import Role


class LoginWithGoogle:
    def __init__(
        self,
        *,
        users: UserRepository,
        refresh_tokens: RefreshTokenRepository,
        credentials: GoogleCredentialRepository,
        google: GoogleIdentityProvider,
        cipher: SecretCipher,
        tokens: TokenService,
        clock: Clock,
        uow: UnitOfWork,
        admin_emails: frozenset[str],
        refresh_ttl_days: int,
    ):
        self._users = users
        self._refresh_tokens = refresh_tokens
        self._credentials = credentials
        self._google = google
        self._cipher = cipher
        self._tokens = tokens
        self._clock = clock
        self._uow = uow
        self._admin_emails = admin_emails
        self._refresh_ttl_days = refresh_ttl_days

    async def execute(self, *, code: str, code_verifier: str) -> LoginResult:
        identity = await self._google.exchange_code(code=code, code_verifier=code_verifier)
        now = self._clock.now()

        user = await self._users.get_by_google_sub(identity.sub)
        if user is None:
            email = identity.email.lower()
            user = User(
                id=uuid4(),
                email=email,
                name=identity.name,
                avatar_url=identity.avatar_url,
                google_sub=identity.sub,
                role=Role.ADMIN if email in self._admin_emails else Role.USER,
                is_active=True,
                created_at=now,
            )
            await self._users.add(user)
        else:
            if not user.is_active:
                raise Forbidden("Cuenta desactivada", code="ACCOUNT_DISABLED")
            user.name = identity.name or user.name
            user.avatar_url = identity.avatar_url
            await self._users.update(user)

        if identity.refresh_token:
            await self._credentials.upsert(
                GoogleCredential(
                    user_id=user.id,
                    refresh_token_encrypted=self._cipher.encrypt(identity.refresh_token),
                    scopes=identity.scopes,
                    updated_at=now,
                )
            )

        raw = self._tokens.new_refresh_token()
        await self._refresh_tokens.add(
            RefreshToken(
                id=uuid4(),
                user_id=user.id,
                token_hash=self._tokens.hash_refresh_token(raw),
                expires_at=now + timedelta(days=self._refresh_ttl_days),
                created_at=now,
            )
        )
        await self._uow.commit()
        return LoginResult(refresh_token=raw, user=user)
