from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from autoapplier.domain.entities.interview import Interview
from autoapplier.domain.entities.job_posting import JobPosting, normalize_technologies
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.value_objects.interview_type import InterviewType
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _job(**overrides) -> JobPosting:
    data = {
        "id": uuid4(),
        "user_id": uuid4(),
        "company": "Acme",
        "position": "Dev",
        "technologies": [],
        "modality": Modality.REMOTE,
        "location": None,
        "seniority": None,
        "salary": None,
        "contact_email": None,
        "url": None,
        "raw_description": "jd",
        "created_at": NOW,
        "updated_at": NOW,
    } | overrides
    return JobPosting(**data)


def test_normalize_technologies_trims_dedups_case_insensitive():
    assert normalize_technologies([" Python", "python", "FastAPI ", "", "  "]) == [
        "Python",
        "FastAPI",
    ]


def test_job_posting_normalizes_on_construction():
    assert _job(technologies=["Go", "go ", "Rust"]).technologies == ["Go", "Rust"]


@pytest.mark.parametrize("field", ["company", "position"])
def test_job_posting_requires_company_and_position(field):
    with pytest.raises(ValidationError):
        _job(**{field: "   "})


def test_salary_min_must_not_exceed_max():
    with pytest.raises(ValidationError):
        Salary(min=Decimal(10), max=Decimal(5))
    assert Salary(min=Decimal(5), max=Decimal(5)).max == 5
    assert Salary(min=Decimal(5)).max is None


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(seconds=1), "upcoming"),
        (timedelta(0), "past"),
        (timedelta(days=-1), "past"),
    ],
)
def test_interview_status_is_derived_from_now(delta, expected):
    iv = Interview(
        id=uuid4(),
        user_id=uuid4(),
        company_name="Acme",
        job_posting_id=None,
        scheduled_at=NOW + delta,
        type=InterviewType.HR,
        job_url=None,
        created_at=NOW,
        updated_at=NOW,
    )
    assert iv.status(NOW) == expected
