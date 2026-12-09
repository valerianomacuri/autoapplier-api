from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import StreamingResponse

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.chat.conversations import (
    CreateConversation,
    DeleteConversation,
    GetHistory,
    ListConversations,
    RenameConversation,
    UpdateEmailDraft,
)
from autoapplier.application.use_cases.chat.run_agent import ResumeConversation, SendMessage
from autoapplier.infrastructure.http.dependencies import (
    get_create_conversation,
    get_current_user,
    get_delete_conversation,
    get_get_history,
    get_list_conversations,
    get_rename_conversation,
    get_resume_conversation,
    get_send_message,
    get_update_email_draft,
)
from autoapplier.infrastructure.http.rate_limit import rate_limited
from autoapplier.infrastructure.http.schemas.chat import (
    ChatMessageOut,
    ConversationOut,
    HistoryOut,
    InterruptOut,
    RenameConversationBody,
    ResumeBody,
    SendMessageBody,
    UpdateEmailDraftBody,
)
from autoapplier.infrastructure.http.sse import sse_response

router = APIRouter(prefix="/chat", tags=["chat"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    current: CurrentUser,
    use_case: Annotated[CreateConversation, Depends(get_create_conversation)],
) -> ConversationOut:
    return ConversationOut.from_domain(await use_case.execute(current.user.id))


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    current: CurrentUser,
    use_case: Annotated[ListConversations, Depends(get_list_conversations)],
) -> list[ConversationOut]:
    return [ConversationOut.from_domain(c) for c in await use_case.execute(current.user.id)]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: UUID,
    body: RenameConversationBody,
    current: CurrentUser,
    use_case: Annotated[RenameConversation, Depends(get_rename_conversation)],
) -> ConversationOut:
    conversation = await use_case.execute(current.user.id, conversation_id, body.title)
    return ConversationOut.from_domain(conversation)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID,
    current: CurrentUser,
    use_case: Annotated[DeleteConversation, Depends(get_delete_conversation)],
) -> Response:
    await use_case.execute(current.user.id, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=HistoryOut,
    response_model_exclude_unset=True,  # `artifacts` ausente (no null) cuando no hay
)
async def get_messages(
    conversation_id: UUID,
    current: CurrentUser,
    use_case: Annotated[GetHistory, Depends(get_get_history)],
) -> HistoryOut:
    history = await use_case.execute(current.user.id, conversation_id)
    return HistoryOut(
        messages=[ChatMessageOut(**m) for m in history.messages],
        pending_interrupt=(
            InterruptOut(**history.pending_interrupt) if history.pending_interrupt else None
        ),
    )


@router.patch(
    "/conversations/{conversation_id}/messages/{message_id}/artifacts/email-draft",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def update_email_draft(
    conversation_id: UUID,
    message_id: str,
    body: UpdateEmailDraftBody,
    current: CurrentUser,
    use_case: Annotated[UpdateEmailDraft, Depends(get_update_email_draft)],
) -> Response:
    await use_case.execute(
        current.user.id,
        conversation_id,
        message_id,
        to=body.to,
        subject=body.subject,
        body=body.body,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/conversations/{conversation_id}/messages",
    dependencies=[Depends(rate_limited("chat"))],
)
async def send_message(
    conversation_id: UUID,
    body: SendMessageBody,
    current: CurrentUser,
    use_case: Annotated[SendMessage, Depends(get_send_message)],
) -> StreamingResponse:
    events = await use_case.execute(current.user, conversation_id, body.content)
    return await sse_response(events)


@router.post(
    "/conversations/{conversation_id}/resume",
    dependencies=[Depends(rate_limited("chat"))],
)
async def resume(
    conversation_id: UUID,
    body: ResumeBody,
    current: CurrentUser,
    use_case: Annotated[ResumeConversation, Depends(get_resume_conversation)],
) -> StreamingResponse:
    events = await use_case.execute(
        current.user,
        conversation_id,
        interrupt_id=body.interrupt_id,
        decision=body.decision,
        edits=body.edits.to_state_edits() if body.edits else None,
    )
    return await sse_response(events)
