from typing import Annotated

from fastapi import APIRouter, Depends, Header

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.email.create_gmail_draft import CreateGmailDraft
from autoapplier.application.use_cases.email.get_capabilities import GetEmailCapabilities
from autoapplier.application.use_cases.email.send_gmail_email import SendGmailEmail
from autoapplier.infrastructure.http.dependencies import (
    get_create_gmail_draft,
    get_current_user,
    get_email_capabilities,
    get_send_gmail_email,
)
from autoapplier.infrastructure.http.rate_limit import rate_limited
from autoapplier.infrastructure.http.schemas.email import (
    DraftOut,
    EmailCapabilitiesOut,
    EmailRequestBody,
    SentOut,
)

router = APIRouter(prefix="/email", tags=["email"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.get("/capabilities", response_model=EmailCapabilitiesOut)
async def capabilities(
    current: CurrentUser,
    use_case: Annotated[GetEmailCapabilities, Depends(get_email_capabilities)],
) -> EmailCapabilitiesOut:
    return EmailCapabilitiesOut.from_domain(await use_case.execute(current.user.id))


@router.post("/drafts", response_model=DraftOut)
async def create_draft(
    body: EmailRequestBody,
    current: CurrentUser,
    use_case: Annotated[CreateGmailDraft, Depends(get_create_gmail_draft)],
) -> DraftOut:
    return DraftOut.from_domain(await use_case.execute(current.user.id, body.to_dto()))


@router.post("/send", response_model=SentOut, dependencies=[Depends(rate_limited("email"))])
async def send_email(
    body: EmailRequestBody,
    current: CurrentUser,
    use_case: Annotated[SendGmailEmail, Depends(get_send_gmail_email)],
    idempotency_key: Annotated[str | None, Header()] = None,
) -> SentOut:
    result = await use_case.execute(current.user.id, body.to_dto(), idempotency_key)
    return SentOut.from_domain(result)
