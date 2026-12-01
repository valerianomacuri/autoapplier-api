from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from autoapplier.application.dto.auth import UserView


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UserOut(CamelModel):
    id: UUID
    email: str
    name: str
    avatar_url: str | None
    role: Literal["user", "admin"]
    gmail_connected: bool

    @classmethod
    def from_view(cls, view: UserView) -> "UserOut":
        u = view.user
        return cls(
            id=u.id,
            email=u.email,
            name=u.name,
            avatar_url=u.avatar_url,
            role=u.role.value,
            gmail_connected=view.gmail_connected,
        )


class AdminUserOut(UserOut):
    is_active: bool
    created_at: datetime

    @classmethod
    def from_view(cls, view: UserView) -> "AdminUserOut":
        u = view.user
        return cls(
            id=u.id,
            email=u.email,
            name=u.name,
            avatar_url=u.avatar_url,
            role=u.role.value,
            gmail_connected=view.gmail_connected,
            is_active=u.is_active,
            created_at=u.created_at,
        )


class SessionOut(CamelModel):
    access_token: str
    expires_in: int
    user: UserOut


class AdminUserPage(CamelModel):
    items: list[AdminUserOut]
    total: int


class AdminUserPatch(CamelModel):
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None
