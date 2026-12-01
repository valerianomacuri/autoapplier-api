from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.admin.change_user_role import ChangeUser
from autoapplier.application.use_cases.admin.list_users import ListUsers
from autoapplier.application.use_cases.auth.authenticate import AuthenticateAccessToken
from autoapplier.application.use_cases.auth.login_with_google import LoginWithGoogle
from autoapplier.application.use_cases.auth.logout import Logout
from autoapplier.application.use_cases.auth.refresh_session import RefreshSession
from autoapplier.domain.errors import Forbidden, Unauthenticated
from autoapplier.domain.value_objects.role import Permission, has_permission
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.db.repositories.auth_repositories import (
    SqlGoogleCredentialRepository,
    SqlRefreshTokenRepository,
    SqlUnitOfWork,
    SqlUserRepository,
)
from autoapplier.infrastructure.db.session import get_session

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_authenticate(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> AuthenticateAccessToken:
    return AuthenticateAccessToken(
        users=SqlUserRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        tokens=request.app.state.tokens,
    )


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    authenticate: AuthenticateAccessToken = Depends(get_authenticate),  # noqa: B008
) -> UserView:
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthenticated()
    return await authenticate.execute(creds.credentials)


def require_permission(permission: Permission) -> Callable[..., UserView]:
    async def dependency(
        current: UserView = Depends(get_current_user),  # noqa: B008
    ) -> UserView:
        if not has_permission(current.user.role, permission):
            raise Forbidden()
        return current

    return dependency


def get_login_with_google(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> LoginWithGoogle:
    s = request.app.state
    return LoginWithGoogle(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        google=s.google,
        cipher=s.cipher,
        tokens=s.tokens,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
        admin_emails=s.settings.admin_emails_list,
        refresh_ttl_days=s.settings.jwt_refresh_ttl_days,
    )


def get_refresh_session(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> RefreshSession:
    s = request.app.state
    return RefreshSession(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        tokens=s.tokens,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
        refresh_ttl_days=s.settings.jwt_refresh_ttl_days,
    )


def get_logout(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> Logout:
    return Logout(
        refresh_tokens=SqlRefreshTokenRepository(session),
        tokens=request.app.state.tokens,
        uow=SqlUnitOfWork(session),
    )


def get_list_users(session: AsyncSession = Depends(get_session)) -> ListUsers:  # noqa: B008
    return ListUsers(
        users=SqlUserRepository(session), credentials=SqlGoogleCredentialRepository(session)
    )


def get_change_user(session: AsyncSession = Depends(get_session)) -> ChangeUser:  # noqa: B008
    return ChangeUser(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        uow=SqlUnitOfWork(session),
    )
