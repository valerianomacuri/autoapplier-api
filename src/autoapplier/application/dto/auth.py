from dataclasses import dataclass

from autoapplier.domain.entities.user import User


@dataclass(frozen=True, slots=True)
class UserView:
    user: User
    gmail_connected: bool


@dataclass(frozen=True, slots=True)
class LoginResult:
    refresh_token: str
    user: User


@dataclass(frozen=True, slots=True)
class SessionResult:
    refresh_token: str
    access_token: str
    expires_in: int
    user_view: UserView


@dataclass(frozen=True, slots=True)
class UserPage:
    items: list[UserView]
    total: int
