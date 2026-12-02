from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..errors import ValidationError


class SalaryPeriod(StrEnum):
    YEAR = "year"
    MONTH = "month"
    HOUR = "hour"


@dataclass(frozen=True, slots=True)
class Salary:
    min: Decimal | None = None
    max: Decimal | None = None
    currency: str | None = None
    period: SalaryPeriod | None = None
    raw: str | None = None

    def __post_init__(self) -> None:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValidationError("salary.min no puede ser mayor que salary.max")
