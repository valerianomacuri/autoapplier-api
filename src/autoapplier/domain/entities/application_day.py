from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID


@dataclass(slots=True)
class ApplicationDay:
    id: UUID
    user_id: UUID
    day: date
    count: int
    updated_at: datetime
