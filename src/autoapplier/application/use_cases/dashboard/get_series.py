from datetime import date, timedelta
from uuid import UUID

from autoapplier.application.dto.dashboard import SeriesPoint
from autoapplier.application.ports.auth import Clock
from autoapplier.application.use_cases.dashboard._dates import (
    load_zone,
    local_midnight,
    month_start,
    week_start,
)
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.repositories.dashboard_repository import DashboardRepository

METRICS = ("applications", "interviews")
GRANULARITIES = ("day", "week", "month")
RANGES = (7, 30, 90, 180, 365)


def _bucket_of(day: date, granularity: str) -> date:
    if granularity == "week":
        return week_start(day)
    if granularity == "month":
        return month_start(day)
    return day


def _next_bucket(bucket: date, granularity: str) -> date:
    if granularity == "week":
        return bucket + timedelta(days=7)
    if granularity == "month":
        return (bucket.replace(day=28) + timedelta(days=4)).replace(day=1)
    return bucket + timedelta(days=1)


class GetDashboardSeries:
    def __init__(self, *, dashboard: DashboardRepository, clock: Clock):
        self._dashboard = dashboard
        self._clock = clock

    async def execute(
        self, user_id: UUID, *, metric: str, granularity: str, range_days: int, tz: str
    ) -> list[SeriesPoint]:
        if metric not in METRICS:
            raise ValidationError("metric inválida", details={"metric": metric})
        if granularity not in GRANULARITIES:
            raise ValidationError("granularity inválida", details={"granularity": granularity})
        if range_days not in RANGES:
            raise ValidationError("range inválido", details={"range": range_days})
        zone = load_zone(tz)

        today = self._clock.now().astimezone(zone).date()
        first_day = today - timedelta(days=range_days - 1)

        if metric == "applications":
            by_day = await self._dashboard.applications_by_day(user_id, first_day, today)
        else:
            by_day = await self._dashboard.interviews_by_local_day(
                user_id,
                tz,
                start=local_midnight(first_day, zone),
                end=local_midnight(today + timedelta(days=1), zone),
            )

        totals: dict[date, int] = {}
        for day, value in by_day.items():
            key = _bucket_of(day, granularity)
            totals[key] = totals.get(key, 0) + value

        points: list[SeriesPoint] = []
        bucket = _bucket_of(first_day, granularity)
        last = _bucket_of(today, granularity)
        while bucket <= last:
            points.append(SeriesPoint(bucket, totals.get(bucket, 0)))
            bucket = _next_bucket(bucket, granularity)
        return points
