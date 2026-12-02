from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.applications.add_applications import AddApplications
from autoapplier.application.use_cases.applications.delete_day import DeleteDay
from autoapplier.application.use_cases.applications.list_days import ListDays
from autoapplier.application.use_cases.applications.set_day_count import SetDayCount
from autoapplier.infrastructure.http.dependencies import (
    get_add_applications,
    get_current_user,
    get_delete_day,
    get_list_days,
    get_set_day_count,
)
from autoapplier.infrastructure.http.schemas.applications import (
    AddApplicationsBody,
    ApplicationDayOut,
    SetDayCountBody,
)

router = APIRouter(prefix="/applications/days", tags=["applications"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.get("", response_model=list[ApplicationDayOut])
async def list_days(
    current: CurrentUser,
    use_case: Annotated[ListDays, Depends(get_list_days)],
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> list[ApplicationDayOut]:
    days = await use_case.execute(current.user.id, from_, to)
    return [ApplicationDayOut.from_domain(d) for d in days]


@router.post("/add", response_model=ApplicationDayOut)
async def add_applications(
    body: AddApplicationsBody,
    current: CurrentUser,
    use_case: Annotated[AddApplications, Depends(get_add_applications)],
) -> ApplicationDayOut:
    result = await use_case.execute(current.user.id, body.day, body.amount)
    return ApplicationDayOut.from_domain(result)


@router.put("/{day}", response_model=ApplicationDayOut)
async def set_day_count(
    day: date,
    body: SetDayCountBody,
    current: CurrentUser,
    use_case: Annotated[SetDayCount, Depends(get_set_day_count)],
) -> ApplicationDayOut:
    result = await use_case.execute(current.user.id, day, body.count)
    return ApplicationDayOut.from_domain(result)


@router.delete("/{day}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_day(
    day: date, current: CurrentUser, use_case: Annotated[DeleteDay, Depends(get_delete_day)]
) -> Response:
    await use_case.execute(current.user.id, day)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
