from uuid import UUID

from autoapplier.application.dto.auth import UserView
from autoapplier.application.ports.auth import UnitOfWork
from autoapplier.domain.errors import LastAdmin, NotFound
from autoapplier.domain.repositories.user_repository import (
    GoogleCredentialRepository,
    RefreshTokenRepository,
    UserRepository,
)
from autoapplier.domain.value_objects.role import Role


class ChangeUser:
    """Cambia rol y/o estado activo de un usuario (PATCH /admin/users/{id})."""

    def __init__(
        self,
        *,
        users: UserRepository,
        refresh_tokens: RefreshTokenRepository,
        credentials: GoogleCredentialRepository,
        uow: UnitOfWork,
    ):
        self._users = users
        self._refresh_tokens = refresh_tokens
        self._credentials = credentials
        self._uow = uow

    async def execute(
        self, *, target_id: UUID, role: Role | None = None, is_active: bool | None = None
    ) -> UserView:
        user = await self._users.get_by_id(target_id)
        if user is None:
            raise NotFound("Usuario no encontrado")

        new_role = role if role is not None else user.role
        new_active = is_active if is_active is not None else user.is_active

        was_active_admin = user.role is Role.ADMIN and user.is_active
        stays_active_admin = new_role is Role.ADMIN and new_active
        if (
            was_active_admin
            and not stays_active_admin
            and await self._users.count_active_admins() <= 1
        ):
            raise LastAdmin()

        user.role = new_role
        user.is_active = new_active
        await self._users.update(user)
        if not new_active:
            await self._refresh_tokens.revoke_all_for_user(user.id)
        await self._uow.commit()

        connected = await self._credentials.get(user.id) is not None
        return UserView(user=user, gmail_connected=connected)
