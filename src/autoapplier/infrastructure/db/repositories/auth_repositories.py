from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.domain.entities.user import GoogleCredential, RefreshToken, User
from autoapplier.domain.value_objects.role import Role
from autoapplier.infrastructure.db.models.user import (
    GoogleCredentialModel,
    RefreshTokenModel,
    UserModel,
)


def _to_user(m: UserModel) -> User:
    return User(
        id=m.id,
        email=m.email,
        name=m.name,
        avatar_url=m.avatar_url,
        google_sub=m.google_sub,
        role=Role(m.role),
        is_active=m.is_active,
        created_at=m.created_at,
    )


class SqlUserRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        m = await self._s.get(UserModel, user_id)
        return _to_user(m) if m else None

    async def get_by_google_sub(self, google_sub: str) -> User | None:
        m = (
            await self._s.execute(select(UserModel).where(UserModel.google_sub == google_sub))
        ).scalar_one_or_none()
        return _to_user(m) if m else None

    async def get_by_email(self, email: str) -> User | None:
        m = (
            await self._s.execute(select(UserModel).where(UserModel.email == email.lower()))
        ).scalar_one_or_none()
        return _to_user(m) if m else None

    async def add(self, user: User) -> None:
        self._s.add(
            UserModel(
                id=user.id,
                email=user.email,
                name=user.name,
                avatar_url=user.avatar_url,
                google_sub=user.google_sub,
                role=user.role.value,
                is_active=user.is_active,
                created_at=user.created_at,
            )
        )
        await self._s.flush()

    async def update(self, user: User) -> None:
        await self._s.execute(
            update(UserModel)
            .where(UserModel.id == user.id)
            .values(
                name=user.name,
                avatar_url=user.avatar_url,
                role=user.role.value,
                is_active=user.is_active,
            )
        )

    async def list_paginated(self, limit: int, offset: int) -> tuple[list[User], int]:
        total = (await self._s.execute(select(func.count()).select_from(UserModel))).scalar_one()
        rows = (
            (
                await self._s.execute(
                    select(UserModel)
                    .order_by(UserModel.created_at.desc(), UserModel.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return [_to_user(m) for m in rows], total

    async def count_active_admins(self) -> int:
        return (
            await self._s.execute(
                select(func.count())
                .select_from(UserModel)
                .where(UserModel.role == Role.ADMIN.value, UserModel.is_active.is_(True))
            )
        ).scalar_one()


class SqlRefreshTokenRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, token: RefreshToken) -> None:
        self._s.add(
            RefreshTokenModel(
                id=token.id,
                user_id=token.user_id,
                token_hash=token.token_hash,
                expires_at=token.expires_at,
                revoked_at=token.revoked_at,
                replaced_by=token.replaced_by,
                created_at=token.created_at,
            )
        )
        await self._s.flush()

    async def get_by_hash(self, token_hash: str) -> RefreshToken | None:
        m = (
            await self._s.execute(
                select(RefreshTokenModel).where(RefreshTokenModel.token_hash == token_hash)
            )
        ).scalar_one_or_none()
        if m is None:
            return None
        return RefreshToken(
            id=m.id,
            user_id=m.user_id,
            token_hash=m.token_hash,
            expires_at=m.expires_at,
            created_at=m.created_at,
            revoked_at=m.revoked_at,
            replaced_by=m.replaced_by,
        )

    async def revoke(self, token_id: UUID, replaced_by: UUID | None = None) -> None:
        await self._s.execute(
            update(RefreshTokenModel)
            .where(RefreshTokenModel.id == token_id)
            .values(revoked_at=datetime.now(UTC), replaced_by=replaced_by)
        )

    async def revoke_all_for_user(self, user_id: UUID) -> None:
        await self._s.execute(
            update(RefreshTokenModel)
            .where(RefreshTokenModel.user_id == user_id, RefreshTokenModel.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )


class SqlGoogleCredentialRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get(self, user_id: UUID) -> GoogleCredential | None:
        m = await self._s.get(GoogleCredentialModel, user_id)
        if m is None:
            return None
        return GoogleCredential(
            user_id=m.user_id,
            refresh_token_encrypted=m.refresh_token_encrypted,
            scopes=m.scopes,
            updated_at=m.updated_at,
        )

    async def upsert(self, credential: GoogleCredential) -> None:
        stmt = pg_insert(GoogleCredentialModel).values(
            user_id=credential.user_id,
            refresh_token_encrypted=credential.refresh_token_encrypted,
            scopes=credential.scopes,
            updated_at=credential.updated_at,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[GoogleCredentialModel.user_id],
            set_={
                "refresh_token_encrypted": stmt.excluded.refresh_token_encrypted,
                "scopes": stmt.excluded.scopes,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await self._s.execute(stmt)

    async def delete(self, user_id: UUID) -> None:
        await self._s.execute(
            delete(GoogleCredentialModel).where(GoogleCredentialModel.user_id == user_id)
        )

    async def connected_user_ids(self, user_ids: list[UUID]) -> set[UUID]:
        if not user_ids:
            return set()
        rows = await self._s.execute(
            select(GoogleCredentialModel.user_id).where(GoogleCredentialModel.user_id.in_(user_ids))
        )
        return set(rows.scalars().all())


class SqlUnitOfWork:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def commit(self) -> None:
        await self._s.commit()

    async def rollback(self) -> None:
        await self._s.rollback()
