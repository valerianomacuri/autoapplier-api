from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.admin.change_user_role import ChangeUser
from autoapplier.application.use_cases.admin.list_users import ListUsers
from autoapplier.application.use_cases.applications.add_applications import AddApplications
from autoapplier.application.use_cases.applications.delete_day import DeleteDay
from autoapplier.application.use_cases.applications.list_days import ListDays
from autoapplier.application.use_cases.applications.set_day_count import SetDayCount
from autoapplier.application.use_cases.auth.authenticate import AuthenticateAccessToken
from autoapplier.application.use_cases.auth.login_with_google import LoginWithGoogle
from autoapplier.application.use_cases.auth.logout import Logout
from autoapplier.application.use_cases.auth.refresh_session import RefreshSession
from autoapplier.application.use_cases.chat.conversations import (
    CreateConversation,
    DeleteConversation,
    GetHistory,
    ListConversations,
    RenameConversation,
    UpdateEmailDraft,
)
from autoapplier.application.use_cases.chat.run_agent import ResumeConversation, SendMessage
from autoapplier.application.use_cases.dashboard.get_series import GetDashboardSeries
from autoapplier.application.use_cases.dashboard.get_summary import GetDashboardSummary
from autoapplier.application.use_cases.email._prepare import EmailPreparer
from autoapplier.application.use_cases.email.create_gmail_draft import CreateGmailDraft
from autoapplier.application.use_cases.email.get_capabilities import GetEmailCapabilities
from autoapplier.application.use_cases.email.send_gmail_email import SendGmailEmail
from autoapplier.application.use_cases.interviews.create_interview import CreateInterview
from autoapplier.application.use_cases.interviews.delete_interview import DeleteInterview
from autoapplier.application.use_cases.interviews.list_interviews import ListInterviews
from autoapplier.application.use_cases.interviews.update_interview import UpdateInterview
from autoapplier.application.use_cases.jobs.delete_job import DeleteJob
from autoapplier.application.use_cases.jobs.get_job import GetJob
from autoapplier.application.use_cases.jobs.list_companies import ListCompanies
from autoapplier.application.use_cases.jobs.list_jobs import ListJobs
from autoapplier.application.use_cases.jobs.update_job import UpdateJob
from autoapplier.application.use_cases.knowledge.delete_document import DeleteDocument
from autoapplier.application.use_cases.knowledge.get_document import GetDocument
from autoapplier.application.use_cases.knowledge.list_documents import ListDocuments
from autoapplier.application.use_cases.knowledge.search_knowledge import SearchKnowledge
from autoapplier.application.use_cases.knowledge.upload_document import UploadDocument
from autoapplier.domain.errors import Forbidden, Unauthenticated
from autoapplier.domain.value_objects.role import Permission, has_permission
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.db.repositories.application_repository import (
    SqlApplicationDayRepository,
)
from autoapplier.infrastructure.db.repositories.auth_repositories import (
    SqlGoogleCredentialRepository,
    SqlRefreshTokenRepository,
    SqlUnitOfWork,
    SqlUserRepository,
)
from autoapplier.infrastructure.db.repositories.conversation_repository import (
    SqlConversationRepository,
)
from autoapplier.infrastructure.db.repositories.dashboard_repository import (
    SqlDashboardRepository,
)
from autoapplier.infrastructure.db.repositories.idempotency_repository import (
    SqlIdempotencyRepository,
)
from autoapplier.infrastructure.db.repositories.interview_repository import (
    SqlInterviewRepository,
)
from autoapplier.infrastructure.db.repositories.job_repository import SqlJobPostingRepository
from autoapplier.infrastructure.db.repositories.knowledge_repository import (
    SqlKnowledgeDocumentRepository,
)
from autoapplier.infrastructure.db.session import get_session
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_authenticate(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> AuthenticateAccessToken:
    return AuthenticateAccessToken(
        users=SqlUserRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        tokens=request.app.state.tokens,
    )


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    authenticate: AuthenticateAccessToken = Depends(get_authenticate),  # noqa: B008
) -> UserView:
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthenticated()
    return await authenticate.execute(creds.credentials)


def require_permission(permission: Permission) -> Callable[..., UserView]:
    async def dependency(
        current: UserView = Depends(get_current_user),  # noqa: B008
    ) -> UserView:
        if not has_permission(current.user.role, permission):
            raise Forbidden()
        return current

    return dependency


def get_login_with_google(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> LoginWithGoogle:
    s = request.app.state
    return LoginWithGoogle(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        google=s.google,
        cipher=s.cipher,
        tokens=s.tokens,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
        admin_emails=s.settings.admin_emails_list,
        refresh_ttl_days=s.settings.jwt_refresh_ttl_days,
    )


def get_refresh_session(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> RefreshSession:
    s = request.app.state
    return RefreshSession(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        tokens=s.tokens,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
        refresh_ttl_days=s.settings.jwt_refresh_ttl_days,
    )


def get_logout(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> Logout:
    return Logout(
        refresh_tokens=SqlRefreshTokenRepository(session),
        tokens=request.app.state.tokens,
        uow=SqlUnitOfWork(session),
    )


def get_list_users(session: AsyncSession = Depends(get_session)) -> ListUsers:  # noqa: B008
    return ListUsers(
        users=SqlUserRepository(session), credentials=SqlGoogleCredentialRepository(session)
    )


def get_change_user(session: AsyncSession = Depends(get_session)) -> ChangeUser:  # noqa: B008
    return ChangeUser(
        users=SqlUserRepository(session),
        refresh_tokens=SqlRefreshTokenRepository(session),
        credentials=SqlGoogleCredentialRepository(session),
        uow=SqlUnitOfWork(session),
    )


# --- B2: jobs, applications, interviews -------------------------------------------------------


def get_list_jobs(session: AsyncSession = Depends(get_session)) -> ListJobs:  # noqa: B008
    return ListJobs(jobs=SqlJobPostingRepository(session))


def get_get_job(session: AsyncSession = Depends(get_session)) -> GetJob:  # noqa: B008
    return GetJob(jobs=SqlJobPostingRepository(session))


def get_update_job(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> UpdateJob:
    return UpdateJob(
        jobs=SqlJobPostingRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_delete_job(session: AsyncSession = Depends(get_session)) -> DeleteJob:  # noqa: B008
    return DeleteJob(jobs=SqlJobPostingRepository(session), uow=SqlUnitOfWork(session))


def get_list_companies(session: AsyncSession = Depends(get_session)) -> ListCompanies:  # noqa: B008
    return ListCompanies(jobs=SqlJobPostingRepository(session))


def get_list_days(session: AsyncSession = Depends(get_session)) -> ListDays:  # noqa: B008
    return ListDays(days=SqlApplicationDayRepository(session))


def get_add_applications(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> AddApplications:
    return AddApplications(
        days=SqlApplicationDayRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_set_day_count(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> SetDayCount:
    return SetDayCount(
        days=SqlApplicationDayRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_delete_day(session: AsyncSession = Depends(get_session)) -> DeleteDay:  # noqa: B008
    return DeleteDay(days=SqlApplicationDayRepository(session), uow=SqlUnitOfWork(session))


def get_list_interviews(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> ListInterviews:
    return ListInterviews(interviews=SqlInterviewRepository(session), clock=request.app.state.clock)


def get_create_interview(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> CreateInterview:
    return CreateInterview(
        interviews=SqlInterviewRepository(session),
        jobs=SqlJobPostingRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_update_interview(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> UpdateInterview:
    return UpdateInterview(
        interviews=SqlInterviewRepository(session),
        jobs=SqlJobPostingRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_delete_interview(
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DeleteInterview:
    return DeleteInterview(interviews=SqlInterviewRepository(session), uow=SqlUnitOfWork(session))


# --- B3: dashboard ----------------------------------------------------------------------------


def get_dashboard_summary(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> GetDashboardSummary:
    return GetDashboardSummary(
        dashboard=SqlDashboardRepository(session), clock=request.app.state.clock
    )


def get_dashboard_series(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> GetDashboardSeries:
    return GetDashboardSeries(
        dashboard=SqlDashboardRepository(session), clock=request.app.state.clock
    )


# --- B4: base de conocimiento -----------------------------------------------------------------


def get_upload_document(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> UploadDocument:
    s = request.app.state
    return UploadDocument(
        documents=SqlKnowledgeDocumentRepository(session),
        storage=s.storage,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
        max_upload_bytes=s.settings.max_upload_mb * 1024 * 1024,
    )


def get_list_documents(
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> ListDocuments:
    return ListDocuments(documents=SqlKnowledgeDocumentRepository(session))


def get_get_document(session: AsyncSession = Depends(get_session)) -> GetDocument:  # noqa: B008
    return GetDocument(documents=SqlKnowledgeDocumentRepository(session))


def get_delete_document(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DeleteDocument:
    return DeleteDocument(
        documents=SqlKnowledgeDocumentRepository(session),
        storage=request.app.state.storage,
        uow=SqlUnitOfWork(session),
    )


def get_search_knowledge(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> SearchKnowledge:
    s = request.app.state
    return SearchKnowledge(
        embedder=s.embedder,
        vectors=PgVectorStore(
            session, min_score=s.settings.min_score, mmr_lambda=s.settings.mmr_lambda
        ),
    )


# --- B5: chat / agente ------------------------------------------------------------------------


def get_create_conversation(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> CreateConversation:
    return CreateConversation(
        conversations=SqlConversationRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_list_conversations(
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> ListConversations:
    return ListConversations(conversations=SqlConversationRepository(session))


def get_rename_conversation(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> RenameConversation:
    return RenameConversation(
        conversations=SqlConversationRepository(session),
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_delete_conversation(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DeleteConversation:
    return DeleteConversation(
        conversations=SqlConversationRepository(session),
        agent=request.app.state.agent,
        artifacts=request.app.state.artifacts,
        uow=SqlUnitOfWork(session),
    )


def get_get_history(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> GetHistory:
    return GetHistory(
        conversations=SqlConversationRepository(session),
        agent=request.app.state.agent,
        artifacts=request.app.state.artifacts,
    )


def get_update_email_draft(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> UpdateEmailDraft:
    return UpdateEmailDraft(
        conversations=SqlConversationRepository(session),
        agent=request.app.state.agent,
        artifacts=request.app.state.artifacts,
    )


def get_send_message(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> SendMessage:
    return SendMessage(
        conversations=SqlConversationRepository(session),
        agent=request.app.state.agent,
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


def get_resume_conversation(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> ResumeConversation:
    return ResumeConversation(
        conversations=SqlConversationRepository(session),
        agent=request.app.state.agent,
        clock=request.app.state.clock,
        uow=SqlUnitOfWork(session),
    )


# --- B6: email (Gmail API)----------------------------------------------------------------


def _email_preparer(request: Request, session: AsyncSession) -> EmailPreparer:
    s = request.app.state
    return EmailPreparer(
        documents=SqlKnowledgeDocumentRepository(session),
        storage=s.storage,
        guard=s.email_guard,
    )


def get_email_capabilities(request: Request) -> GetEmailCapabilities:
    s = request.app.state
    return GetEmailCapabilities(credentials=s.google_credentials, gateway=s.email_gateway)


def get_create_gmail_draft(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> CreateGmailDraft:
    s = request.app.state
    return CreateGmailDraft(
        preparer=_email_preparer(request, session),
        gateway=s.email_gateway,
        credentials=s.google_credentials,
    )


def get_send_gmail_email(
    request: Request,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> SendGmailEmail:
    s = request.app.state
    return SendGmailEmail(
        preparer=_email_preparer(request, session),
        gateway=s.email_gateway,
        credentials=s.google_credentials,
        idempotency=SqlIdempotencyRepository(session),
        conversations=SqlConversationRepository(session),
        agent=s.agent,
        artifacts=s.artifacts,
        clock=s.clock,
        uow=SqlUnitOfWork(session),
    )
