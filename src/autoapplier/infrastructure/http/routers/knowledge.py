from typing import Annotated, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Request,
    Response,
    UploadFile,
    status,
)

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.knowledge.delete_document import DeleteDocument
from autoapplier.application.use_cases.knowledge.get_document import GetDocument
from autoapplier.application.use_cases.knowledge.list_documents import ListDocuments
from autoapplier.application.use_cases.knowledge.upload_document import UploadDocument
from autoapplier.domain.value_objects.knowledge import DocumentKind
from autoapplier.infrastructure.http.dependencies import (
    get_current_user,
    get_delete_document,
    get_get_document,
    get_list_documents,
    get_upload_document,
)
from autoapplier.infrastructure.http.ingestion import run_ingestion
from autoapplier.infrastructure.http.schemas.knowledge import KnowledgeDocumentOut

router = APIRouter(prefix="/knowledge/documents", tags=["knowledge"])

CurrentUser = Annotated[UserView, Depends(get_current_user)]


@router.post("", response_model=KnowledgeDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    background: BackgroundTasks,
    current: CurrentUser,
    use_case: Annotated[UploadDocument, Depends(get_upload_document)],
    file: Annotated[UploadFile, File()],
    kind: Annotated[Literal["cv", "projects", "experience", "other"], Form()],
) -> KnowledgeDocumentOut:
    max_bytes = request.app.state.settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)  # +1 para detectar que se pasó sin leerlo entero
    doc = await use_case.execute(
        current.user.id,
        filename=file.filename or "documento",
        declared_mime=file.content_type,
        kind=DocumentKind(kind),
        data=data,
    )
    background.add_task(run_ingestion, request.app, doc.id)
    return KnowledgeDocumentOut.from_domain(doc)


@router.get("", response_model=list[KnowledgeDocumentOut])
async def list_documents(
    current: CurrentUser, use_case: Annotated[ListDocuments, Depends(get_list_documents)]
) -> list[KnowledgeDocumentOut]:
    return [KnowledgeDocumentOut.from_domain(d) for d in await use_case.execute(current.user.id)]


@router.get("/{document_id}", response_model=KnowledgeDocumentOut)
async def get_document(
    document_id: UUID,
    current: CurrentUser,
    use_case: Annotated[GetDocument, Depends(get_get_document)],
) -> KnowledgeDocumentOut:
    return KnowledgeDocumentOut.from_domain(await use_case.execute(current.user.id, document_id))


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: UUID,
    current: CurrentUser,
    use_case: Annotated[DeleteDocument, Depends(get_delete_document)],
) -> Response:
    await use_case.execute(current.user.id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
