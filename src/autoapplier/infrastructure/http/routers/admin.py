from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from autoapplier.application.use_cases.admin.change_user_role import ChangeUser
from autoapplier.application.use_cases.admin.list_users import ListUsers
from autoapplier.domain.value_objects.role import Permission, Role
from autoapplier.infrastructure.http.dependencies import (
    get_change_user,
    get_list_users,
    require_permission,
)
from autoapplier.infrastructure.http.schemas.auth import (
    AdminUserOut,
    AdminUserPage,
    AdminUserPatch,
)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get(
    "/users",
    response_model=AdminUserPage,
    dependencies=[Depends(require_permission(Permission.ADMIN_USERS_READ))],
)
async def list_users(
    use_case: Annotated[ListUsers, Depends(get_list_users)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserPage:
    page = await use_case.execute(limit=limit, offset=offset)
    return AdminUserPage(items=[AdminUserOut.from_view(v) for v in page.items], total=page.total)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserOut,
    dependencies=[Depends(require_permission(Permission.ADMIN_USERS_WRITE))],
)
async def patch_user(
    user_id: UUID,
    body: AdminUserPatch,
    use_case: Annotated[ChangeUser, Depends(get_change_user)],
) -> AdminUserOut:
    view = await use_case.execute(
        target_id=user_id,
        role=Role(body.role) if body.role else None,
        is_active=body.is_active,
    )
    return AdminUserOut.from_view(view)
