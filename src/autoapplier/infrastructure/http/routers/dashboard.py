from typing import Annotated

from fastapi import APIRouter, Depends, Query

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.dashboard.get_series import GetDashboardSeries
from autoapplier.application.use_cases.dashboard.get_summary import GetDashboardSummary
from autoapplier.infrastructure.http.dependencies import (
    get_current_user,
    get_dashboard_series,
    get_dashboard_summary,
)
from autoapplier.infrastructure.http.schemas.dashboard import (
    DashboardSummaryOut,
    Granularity,
    Metric,
    SeriesPointOut,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.get("/summary", response_model=DashboardSummaryOut)
async def summary(
    current: CurrentUser,
    use_case: Annotated[GetDashboardSummary, Depends(get_dashboard_summary)],
    tz: str = "UTC",
) -> DashboardSummaryOut:
    return DashboardSummaryOut.from_domain(await use_case.execute(current.user.id, tz))


@router.get("/series", response_model=list[SeriesPointOut])
async def series(
    current: CurrentUser,
    use_case: Annotated[GetDashboardSeries, Depends(get_dashboard_series)],
    metric: Metric,
    granularity: Granularity,
    range_: Annotated[int, Query(alias="range")],
    tz: str = "UTC",
) -> list[SeriesPointOut]:
    points = await use_case.execute(
        current.user.id, metric=metric, granularity=granularity, range_days=range_, tz=tz
    )
    return [SeriesPointOut.from_domain(p) for p in points]
