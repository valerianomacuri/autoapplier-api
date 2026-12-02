from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from autoapplier.application.dto.auth import UserView
from autoapplier.application.dto.jobs import JobListQuery
from autoapplier.application.use_cases.jobs.delete_job import DeleteJob
from autoapplier.application.use_cases.jobs.get_job import GetJob
from autoapplier.application.use_cases.jobs.list_companies import ListCompanies
from autoapplier.application.use_cases.jobs.list_jobs import ListJobs
from autoapplier.application.use_cases.jobs.update_job import UpdateJob
from autoapplier.domain.value_objects.modality import Modality
from autoapplier.infrastructure.http.dependencies import (
    get_current_user,
    get_delete_job,
    get_get_job,
    get_list_companies,
    get_list_jobs,
    get_update_job,
)
from autoapplier.infrastructure.http.schemas.jobs import JobOut, JobPage, JobPatch

router = APIRouter(prefix="/jobs", tags=["jobs"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.get("", response_model=JobPage)
async def list_jobs(
    current: CurrentUser,
    use_case: Annotated[ListJobs, Depends(get_list_jobs)],
    q: str | None = None,
    modality: Literal["remote", "hybrid", "onsite", "unknown"] | None = None,
    sort: Literal["createdAt:desc", "createdAt:asc"] = "createdAt:desc",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobPage:
    page = await use_case.execute(
        JobListQuery(
            user_id=current.user.id,
            q=q,
            modality=Modality(modality) if modality else None,
            newest_first=sort == "createdAt:desc",
            limit=limit,
            offset=offset,
        )
    )
    return JobPage(items=[JobOut.from_domain(j) for j in page.items], total=page.total)


# Debe declararse antes de "/{job_id}" para que "companies" no se interprete como UUID.
@router.get("/companies", response_model=list[str])
async def list_companies(
    current: CurrentUser, use_case: Annotated[ListCompanies, Depends(get_list_companies)]
) -> list[str]:
    return await use_case.execute(current.user.id)


@router.get("/{job_id}", response_model=JobOut)
async def get_job(
    job_id: UUID, current: CurrentUser, use_case: Annotated[GetJob, Depends(get_get_job)]
) -> JobOut:
    return JobOut.from_domain(await use_case.execute(current.user.id, job_id))


@router.patch("/{job_id}", response_model=JobOut)
async def patch_job(
    job_id: UUID,
    body: JobPatch,
    current: CurrentUser,
    use_case: Annotated[UpdateJob, Depends(get_update_job)],
) -> JobOut:
    job = await use_case.execute(current.user.id, job_id, body.to_changes())
    return JobOut.from_domain(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(
    job_id: UUID, current: CurrentUser, use_case: Annotated[DeleteJob, Depends(get_delete_job)]
) -> Response:
    await use_case.execute(current.user.id, job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
