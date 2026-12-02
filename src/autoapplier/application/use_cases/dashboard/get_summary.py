from datetime import date, timedelta
from uuid import UUID

from autoapplier.application.dto.dashboard import (
    ApplicationsSummary,
    DashboardSummary,
    InterviewsSummary,
    NextInterview,
)
from autoapplier.application.ports.auth import Clock
from autoapplier.application.use_cases.dashboard._dates import (
    load_zone,
    local_midnight,
    month_start,
    week_start,
)
from autoapplier.domain.repositories.dashboard_repository import DashboardRepository
from autoapplier.domain.value_objects.interview_type import InterviewType

_EPSILON = timedelta(microseconds=1)


def _window_sum(by_day: dict[date, int], today: date, days: int) -> int:
    start = today - timedelta(days=days - 1)
    return sum(v for d, v in by_day.items() if start <= d <= today)


class GetDashboardSummary:
    def __init__(self, *, dashboard: DashboardRepository, clock: Clock):
        self._dashboard = dashboard
        self._clock = clock

    async def execute(self, user_id: UUID, tz: str) -> DashboardSummary:
        zone = load_zone(tz)
        now = self._clock.now()
        today = now.astimezone(zone).date()
        repo = self._dashboard

        # Aplicaciones: la ventana más larga (90 d) cubre la semana y el mes actuales.
        by_day = await repo.applications_by_day(user_id, today - timedelta(days=89), today)
        last_7d = _window_sum(by_day, today, 7)
        last_30d = _window_sum(by_day, today, 30)
        applications = ApplicationsSummary(
            total=await repo.applications_total(user_id),
            today=by_day.get(today, 0),
            last_7d=last_7d,
            last_30d=last_30d,
            last_90d=_window_sum(by_day, today, 90),
            this_week=sum(v for d, v in by_day.items() if week_start(today) <= d <= today),
            this_month=sum(v for d, v in by_day.items() if month_start(today) <= d <= today),
            avg_per_day_7d=round(last_7d / 7, 2),
            avg_per_day_30d=round(last_30d / 30, 2),
        )

        # Entrevistas: ventanas de días locales como instantes. Las "pasadas" llegan hasta `now`
        # inclusive (coincide con Interview.status: scheduled_at <= now => past).
        monday = week_start(today)
        past_end = now + _EPSILON
        nxt = await repo.next_interview(user_id, now)
        by_type = await repo.interviews_by_type(user_id)
        interviews = InterviewsSummary(
            total=await repo.interviews_total(user_id),
            this_week=await repo.count_interviews(
                user_id,
                start=local_midnight(monday, zone),
                end=local_midnight(monday + timedelta(days=7), zone),
            ),
            last_7d=await repo.count_interviews(
                user_id, start=local_midnight(today - timedelta(days=6), zone), end=past_end
            ),
            last_30d=await repo.count_interviews(
                user_id, start=local_midnight(today - timedelta(days=29), zone), end=past_end
            ),
            upcoming_count=await repo.count_interviews(user_id, start=past_end, end=None),
            next=(
                NextInterview(nxt.id, nxt.company_name, nxt.type, nxt.scheduled_at) if nxt else None
            ),
            by_type={t: by_type.get(t, 0) for t in InterviewType},
        )
        return DashboardSummary(applications=applications, interviews=interviews)
