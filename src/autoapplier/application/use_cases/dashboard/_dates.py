from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from autoapplier.domain.errors import ValidationError


def load_zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationError("Zona horaria inválida", details={"tz": tz}) from exc


def local_midnight(day: date, zone: ZoneInfo) -> datetime:
    """Inicio del día local como instante aware."""
    return datetime.combine(day, time.min, tzinfo=zone)


def week_start(day: date) -> date:
    """Lunes de la semana ISO."""
    return day - timedelta(days=day.weekday())


def month_start(day: date) -> date:
    return day.replace(day=1)
