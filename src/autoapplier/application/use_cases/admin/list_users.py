from autoapplier.application.dto.auth import UserPage, UserView
from autoapplier.domain.repositories.user_repository import (
    GoogleCredentialRepository,
    UserRepository,
)


class ListUsers:
    def __init__(self, *, users: UserRepository, credentials: GoogleCredentialRepository):
        self._users = users
        self._credentials = credentials

    async def execute(self, *, limit: int, offset: int) -> UserPage:
        items, total = await self._users.list_paginated(limit, offset)
        connected = await self._credentials.connected_user_ids([u.id for u in items])
        return UserPage(
            items=[UserView(user=u, gmail_connected=u.id in connected) for u in items],
            total=total,
        )
