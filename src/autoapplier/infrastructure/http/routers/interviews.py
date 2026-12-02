from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.interviews.create_interview import CreateInterview
from autoapplier.application.use_cases.interviews.delete_interview import DeleteInterview
from autoapplier.application.use_cases.interviews.list_interviews import ListInterviews
from autoapplier.application.use_cases.interviews.update_interview import UpdateInterview
from autoapplier.domain.value_objects.interview_type import InterviewType
from autoapplier.infrastructure.http.dependencies import (
    get_create_interview,
    get_current_user,
    get_delete_interview,
    get_list_interviews,
    get_update_interview,
)
from autoapplier.infrastructure.http.schemas.interviews import (
    InterviewCreate,
    InterviewOut,
    InterviewPatch,
    InterviewTypeLiteral,
)

router = APIRouter(prefix="/interviews", tags=["interviews"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.get("", response_model=list[InterviewOut])
async def list_interviews(
    current: CurrentUser,
    use_case: Annotated[ListInterviews, Depends(get_list_interviews)],
    status_: Annotated[Literal["upcoming", "past", "all"], Query(alias="status")] = "all",
    type: InterviewTypeLiteral | None = None,
) -> list[InterviewOut]:
    views = await use_case.execute(
        current.user.id, status=status_, type=InterviewType(type) if type else None
    )
    return [InterviewOut.from_view(v) for v in views]


@router.post("", response_model=InterviewOut, status_code=status.HTTP_201_CREATED)
async def create_interview(
    body: InterviewCreate,
    current: CurrentUser,
    use_case: Annotated[CreateInterview, Depends(get_create_interview)],
) -> InterviewOut:
    view = await use_case.execute(
        current.user.id,
        company_name=body.company_name,
        job_posting_id=body.job_posting_id,
        scheduled_at=body.scheduled_at,
        type=InterviewType(body.type),
        job_url=body.job_url,
    )
    return InterviewOut.from_view(view)


@router.patch("/{interview_id}", response_model=InterviewOut)
async def patch_interview(
    interview_id: UUID,
    body: InterviewPatch,
    current: CurrentUser,
    use_case: Annotated[UpdateInterview, Depends(get_update_interview)],
) -> InterviewOut:
    view = await use_case.execute(current.user.id, interview_id, body.to_changes())
    return InterviewOut.from_view(view)


@router.delete("/{interview_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_interview(
    interview_id: UUID,
    current: CurrentUser,
    use_case: Annotated[DeleteInterview, Depends(get_delete_interview)],
) -> Response:
    await use_case.execute(current.user.id, interview_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
