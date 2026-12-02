"""Crea el usuario de evaluación en la DB de test e ingiere los fixtures ficticios.

Usa los mismos casos de uso que producción (`UploadDocument` + `IngestDocument`).
Es idempotente: si el usuario ya tiene sus documentos `ready`, no hace nada (`--force` resiembra).

    uv run python -m evals.seed [--force]
"""

import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from autoapplier.application.use_cases.knowledge.delete_document import DeleteDocument
from autoapplier.application.use_cases.knowledge.ingest_document import IngestDocument
from autoapplier.application.use_cases.knowledge.upload_document import UploadDocument
from autoapplier.domain.entities.user import User
from autoapplier.domain.value_objects.knowledge import DocumentKind, DocumentStatus
from autoapplier.domain.value_objects.role import Role
from autoapplier.infrastructure.db.repositories.auth_repositories import (
    SqlUnitOfWork,
    SqlUserRepository,
)
from autoapplier.infrastructure.db.repositories.knowledge_repository import (
    SqlKnowledgeDocumentRepository,
)
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore
from evals.common import DATASETS, EvalStack, build_stack, missing_openai_config

EVAL_USER_EMAIL = "marina.eval@example.com"
EVAL_USER_NAME = "Marina Quiroga"

_MIME = {".pdf": "application/pdf", ".md": "text/markdown"}

FIXTURES: list[tuple[str, DocumentKind]] = [
    ("cv_ficticio.pdf", DocumentKind.CV),
    ("proyectos.md", DocumentKind.PROJECTS),
    ("experiencia.md", DocumentKind.EXPERIENCE),
]


@dataclass(frozen=True, slots=True)
class EvalUser:
    id: UUID
    name: str
    email: str


async def _get_or_create_user(stack: EvalStack) -> EvalUser:
    async with stack.sessionmaker() as session:
        users = SqlUserRepository(session)
        user = await users.get_by_email(EVAL_USER_EMAIL)
        if user is None:
            user = User(
                id=uuid4(),
                email=EVAL_USER_EMAIL,
                name=EVAL_USER_NAME,
                avatar_url=None,
                google_sub="eval-user-sub",
                role=Role.USER,
                is_active=True,
                created_at=stack.clock.now(),
            )
            await users.add(user)
            await session.commit()
        return EvalUser(id=user.id, name=user.name, email=user.email)


async def _is_seeded(stack: EvalStack, user_id: UUID) -> bool:
    async with stack.sessionmaker() as session:
        docs = await SqlKnowledgeDocumentRepository(session).list_for_user(user_id)
    ready = {d.filename for d in docs if d.status is DocumentStatus.READY}
    return {name for name, _ in FIXTURES} <= ready


async def _wipe_documents(stack: EvalStack, user_id: UUID) -> None:
    async with stack.sessionmaker() as session:
        repo = SqlKnowledgeDocumentRepository(session)
        docs = await repo.list_for_user(user_id)
        delete = DeleteDocument(documents=repo, storage=stack.storage, uow=SqlUnitOfWork(session))
        for doc in docs:
            await delete.execute(user_id, doc.id)


async def _ingest_fixtures(stack: EvalStack, user_id: UUID) -> None:
    for filename, kind in FIXTURES:
        data = (DATASETS / "fixtures" / filename).read_bytes()
        async with stack.sessionmaker() as session:
            doc = await UploadDocument(
                documents=SqlKnowledgeDocumentRepository(session),
                storage=stack.storage,
                clock=stack.clock,
                uow=SqlUnitOfWork(session),
                max_upload_bytes=stack.settings.max_upload_mb * 1024 * 1024,
            ).execute(
                user_id,
                filename=filename,
                declared_mime=_MIME[Path(filename).suffix],
                kind=kind,
                data=data,
            )
        async with stack.sessionmaker() as session:
            await IngestDocument(
                documents=SqlKnowledgeDocumentRepository(session),
                storage=stack.storage,
                parser=stack.parser,
                chunker=stack.chunker,
                embedder=stack.embedder,
                vectors=PgVectorStore(
                    session,
                    min_score=stack.settings.min_score,
                    mmr_lambda=stack.settings.mmr_lambda,
                ),
                uow=SqlUnitOfWork(session),
            ).execute(doc.id)


async def seed(stack: EvalStack, *, force: bool = False) -> EvalUser:
    """Garantiza el usuario de evaluación con los 3 fixtures ingeridos (`ready`)."""
    user = await _get_or_create_user(stack)
    if not force and await _is_seeded(stack, user.id):
        return user
    await _wipe_documents(stack, user.id)
    await _ingest_fixtures(stack, user.id)
    if not await _is_seeded(stack, user.id):
        raise RuntimeError("La ingesta de los fixtures no terminó en `ready`; revisa los logs.")
    return user


async def _main(force: bool) -> None:
    stack = build_stack()
    if error := missing_openai_config(stack.settings):
        raise SystemExit(error)
    try:
        user = await seed(stack, force=force)
    finally:
        await stack.dispose()
    print(f"Usuario de evaluación listo: {user.email} ({user.id})")


if __name__ == "__main__":
    if sys.platform == "win32":  # psycopg async no funciona con ProactorEventLoop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_main("--force" in sys.argv))
