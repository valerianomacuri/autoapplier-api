from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ..errors import ValidationError
from ..value_objects.modality import Modality
from ..value_objects.salary import Salary


def normalize_technologies(items: list[str]) -> list[str]:
    """Trim, descarta vacíos y quita duplicados sin distinguir mayúsculas (conserva el primero)."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        value = item.strip()
        if value and value.lower() not in seen:
            seen.add(value.lower())
            result.append(value)
    return result


@dataclass(slots=True)
class JobPosting:
    id: UUID
    user_id: UUID
    company: str
    position: str
    technologies: list[str]
    modality: Modality
    location: str | None
    seniority: str | None
    salary: Salary | None
    contact_email: str | None
    url: str | None
    raw_description: str
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        self.company = self.company.strip()
        self.position = self.position.strip()
        if not self.company:
            raise ValidationError("company no puede estar vacío")
        if not self.position:
            raise ValidationError("position no puede estar vacío")
        self.technologies = normalize_technologies(self.technologies)
