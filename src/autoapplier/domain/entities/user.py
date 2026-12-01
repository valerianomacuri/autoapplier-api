from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ..value_objects.role import Role


@dataclass(slots=True)
class User:
    id: UUID
    email: str
    name: str
    avatar_url: str | None
    google_sub: str
    role: Role
    is_active: bool
    created_at: datetime


@dataclass(slots=True)
class RefreshToken:
    id: UUID
    user_id: UUID
    token_hash: str
    expires_at: datetime
    created_at: datetime
    revoked_at: datetime | None = None
    replaced_by: UUID | None = None


@dataclass(slots=True)
class GoogleCredential:
    user_id: UUID
    refresh_token_encrypted: str
    scopes: str
    updated_at: datetime
