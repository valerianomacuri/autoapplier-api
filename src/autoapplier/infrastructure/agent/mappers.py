"""Conversiones entre el `job` del estado (dict snake_case) y el DTO camelCase / dominio."""

from decimal import Decimal, InvalidOperation
from typing import Any

from autoapplier.application.dto.jobs import JobPostingInput
from autoapplier.domain.errors import ValidationError
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.domain.value_objects.salary import Salary, SalaryPeriod
from autoapplier.infrastructure.agent.schemas import ExtractedJob

JOB_FIELDS = (
    "company",
    "position",
    "technologies",
    "modality",
    "location",
    "seniority",
    "salary",
    "contact_email",
    "url",
    "raw_description",
)
_CAMEL = {"contact_email": "contactEmail", "raw_description": "rawDescription"}
_SALARY_FIELDS = ("min", "max", "currency", "period", "raw")


def job_from_extraction(extracted: ExtractedJob, raw_description: str) -> dict[str, Any]:
    job = extracted.model_dump(mode="json")
    job["raw_description"] = raw_description
    if job["salary"] is not None and not any(v is not None for v in job["salary"].values()):
        job["salary"] = None
    return job


def job_to_dto(job: dict[str, Any]) -> dict[str, Any]:
    """`JobPostingInput` del contrato (camelCase)."""
    return {_CAMEL.get(name, name): job.get(name) for name in JOB_FIELDS}


def apply_edits(job: dict[str, Any], edits: dict[str, Any] | None) -> dict[str, Any]:
    """Aplica solo los campos editables presentes en `edits` (snake_case)."""
    merged = dict(job)
    for name, value in (edits or {}).items():
        if name in JOB_FIELDS:
            merged[name] = value
    return merged


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError("Salario inválido") from exc


def job_to_input(job: dict[str, Any]) -> JobPostingInput:
    """Dict del estado → `JobPostingInput` de dominio. Lanza `ValidationError` si es inválido."""
    try:
        modality = Modality(job.get("modality") or "unknown")
    except ValueError as exc:
        raise ValidationError("modality inválida") from exc
    salary = None
    raw_salary = job.get("salary")
    if raw_salary:
        try:
            period = SalaryPeriod(raw_salary["period"]) if raw_salary.get("period") else None
        except ValueError as exc:
            raise ValidationError("salary.period inválido") from exc
        salary = Salary(
            min=_decimal(raw_salary.get("min")),
            max=_decimal(raw_salary.get("max")),
            currency=raw_salary.get("currency"),
            period=period,
            raw=raw_salary.get("raw"),
        )
    return JobPostingInput(
        company=str(job.get("company") or ""),
        position=str(job.get("position") or ""),
        raw_description=str(job.get("raw_description") or ""),
        technologies=[str(t) for t in job.get("technologies") or []],
        modality=modality,
        location=job.get("location"),
        seniority=job.get("seniority"),
        salary=salary,
        contact_email=job.get("contact_email"),
        url=job.get("url"),
    )
