from uuid import UUID

from sqlalchemy import text
from tests.file_factories import make_blank_pdf, make_docx, make_pdf
from tests.integration.conftest import bearer, identity, login

from autoapplier.application.use_cases.knowledge.search_knowledge import SearchKnowledge
from autoapplier.infrastructure.rag.pgvector_store import PgVectorStore
from autoapplier.infrastructure.rag.retriever import KnowledgeRetriever

API = "/api/v1/knowledge/documents"
PDF = "application/pdf"


async def _two_users(fake_google, new_client):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    return a, b


async def _upload(client, session, data: bytes, name="cv.pdf", mime=PDF, kind="cv"):
    return await client.post(
        API, headers=bearer(session), files={"file": (name, data, mime)}, data={"kind": kind}
    )


def _search(app, session_db) -> SearchKnowledge:
    return SearchKnowledge(
        embedder=app.state.embedder,
        vectors=PgVectorStore(session_db, min_score=0.0),
    )


async def test_requires_auth(client):
    assert (await client.get(API)).status_code == 401
    assert (await client.post(API)).status_code == 401


async def test_upload_pdf_becomes_ready(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    pdf = make_pdf(["Experiencia con FastAPI y Python en backend", "Proyectos con PostgreSQL"])
    r = await _upload(client, a, pdf)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending"  # la respuesta se arma antes de la ingesta
    doc_id = r.json()["id"]

    r = await client.get(f"{API}/{doc_id}", headers=bearer(a))
    body = r.json()
    assert body["status"] == "ready"
    assert body["chunkCount"] > 0
    assert body["errorMessage"] is None
    assert "storagePath" not in body
    assert {"id", "filename", "mimeType", "kind", "sizeBytes", "createdAt"} <= set(body)

    listed = (await client.get(API, headers=bearer(a))).json()
    assert [d["id"] for d in listed] == [doc_id]


async def test_scanned_pdf_fails_with_clear_message(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    r = await _upload(client, a, make_blank_pdf(), name="scan.pdf")
    assert r.status_code == 201
    body = (await client.get(f"{API}/{r.json()['id']}", headers=bearer(a))).json()
    assert body["status"] == "failed"
    assert body["errorMessage"] == "PDF escaneado sin texto"
    assert body["chunkCount"] == 0


async def test_docx_and_markdown_are_ingested(client, fake_google, new_client):
    a, _ = await _two_users(fake_google, new_client)
    docx = make_docx([("heading", "Experiencia"), ("p", "Trabajé con Django y FastAPI")])
    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    r1 = await _upload(client, a, docx, name="cv.docx", mime=docx_mime)
    r2 = await _upload(
        client, a, b"# Proyectos\nUn bot de Telegram", name="p.md", mime="text/markdown"
    )
    for r in (r1, r2):
        body = (await client.get(f"{API}/{r.json()['id']}", headers=bearer(a))).json()
        assert body["status"] == "ready", body
        assert body["chunkCount"] > 0


async def test_upload_rejections(client, fake_google, new_client, app):
    a, _ = await _two_users(fake_google, new_client)
    # tipo no soportado
    r = await _upload(client, a, b"MZ...", name="x.exe", mime="application/octet-stream")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    # MIME no coincide con la extensión
    r = await _upload(client, a, make_pdf(["hola"]), mime="text/plain")
    assert r.status_code == 415
    # firma inválida: dice PDF pero no lo es
    r = await _upload(client, a, b"esto no es un pdf")
    assert r.status_code == 415
    # demasiado grande
    big = b"%PDF-" + b"0" * (10 * 1024 * 1024)
    r = await _upload(client, a, big)
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FILE_TOO_LARGE"
    # kind inválido → 422
    r = await _upload(client, a, make_pdf(["hola"]), kind="otro")
    assert r.status_code == 422


async def test_filename_is_sanitized_and_stored_by_id(client, fake_google, new_client, app):
    a, _ = await _two_users(fake_google, new_client)
    r = await _upload(client, a, make_pdf(["hola mundo"]), name="../../etc/mi cv?.pdf")
    assert r.status_code == 201
    assert "/" not in r.json()["filename"]
    assert ".." not in r.json()["filename"]
    stored = list((app.state.storage.resolve(a["user"]["id"])).glob("*.pdf"))
    assert [p.stem for p in stored] == [r.json()["id"]]


async def test_other_users_documents_are_404(client, fake_google, new_client):
    a, b = await _two_users(fake_google, new_client)
    doc_id = (await _upload(client, a, make_pdf(["secreto de A"]))).json()["id"]
    assert (await client.get(f"{API}/{doc_id}", headers=bearer(b))).status_code == 404
    assert (await client.delete(f"{API}/{doc_id}", headers=bearer(b))).status_code == 404
    assert (await client.get(API, headers=bearer(b))).json() == []
    # A sigue viéndolo
    assert (await client.get(f"{API}/{doc_id}", headers=bearer(a))).status_code == 200


async def test_delete_removes_chunks_and_file(client, fake_google, new_client, app):
    a, _ = await _two_users(fake_google, new_client)
    doc_id = (await _upload(client, a, make_pdf(["Experiencia con FastAPI"]))).json()["id"]
    path = app.state.storage.resolve(f"{a['user']['id']}/{doc_id}.pdf")
    assert path.exists()

    r = await client.delete(f"{API}/{doc_id}", headers=bearer(a))
    assert r.status_code == 204
    assert not path.exists()
    assert (await client.get(f"{API}/{doc_id}", headers=bearer(a))).status_code == 404
    async with app.state.sessionmaker() as s:
        count = (
            await s.execute(
                text("SELECT count(*) FROM document_chunks WHERE document_id = :d"),
                {"d": UUID(doc_id)},
            )
        ).scalar_one()
    assert count == 0


async def test_search_is_isolated_between_users(client, fake_google, new_client, app):
    a, b = await _two_users(fake_google, new_client)
    await _upload(client, a, make_pdf(["Desarrollador backend con FastAPI y Python"]), name="a.pdf")
    await _upload(client, b, make_pdf(["Cocinero experto en pastelería francesa"]), name="b.pdf")

    async with app.state.sessionmaker() as s:
        search = _search(app, s)
        for query in ("experiencia con FastAPI", "pastelería francesa", "cualquier cosa"):
            for me, other_file in ((a, "b.pdf"), (b, "a.pdf")):
                results = await search.execute(UUID(me["user"]["id"]), query, k=10)
                assert results, "el usuario debe ver sus propios chunks"
                assert all(other_file not in r.source for r in results)
                assert all(other_file not in r.content for r in results)


async def test_search_returns_decreasing_scores_with_page_source(
    client, fake_google, new_client, app
):
    a, _ = await _two_users(fake_google, new_client)
    pdf = make_pdf(
        [
            "Experiencia con FastAPI construyendo APIs",
            "Estudios de ingenieria en la universidad",
            "Hobbies: ajedrez y senderismo",
        ]
    )
    await _upload(client, a, pdf, name="cv.pdf")
    async with app.state.sessionmaker() as s:
        results = await _search(app, s).execute(
            UUID(a["user"]["id"]), "experiencia con FastAPI", k=3
        )
    assert results
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)
    assert results[0].source == "cv.pdf#p1"
    assert results[0].kind == "cv"
    assert "FastAPI" in results[0].content


async def test_search_filters_by_kind(client, fake_google, new_client, app):
    from autoapplier.domain.value_objects.knowledge import DocumentKind

    a, _ = await _two_users(fake_google, new_client)
    await _upload(client, a, make_pdf(["FastAPI en mi CV"]), name="cv.pdf", kind="cv")
    await _upload(client, a, make_pdf(["FastAPI en mis proyectos"]), name="p.pdf", kind="projects")
    async with app.state.sessionmaker() as s:
        results = await _search(app, s).execute(
            UUID(a["user"]["id"]), "FastAPI", k=5, kinds=[DocumentKind.PROJECTS]
        )
    assert results
    assert {r.kind for r in results} == {"projects"}


async def test_search_without_documents_is_empty(fake_google, new_client, app):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    async with app.state.sessionmaker() as s:
        assert await _search(app, s).execute(UUID(a["user"]["id"]), "FastAPI") == []


async def test_knowledge_retriever_uses_same_path(client, fake_google, new_client, app):
    a, _ = await _two_users(fake_google, new_client)
    await _upload(client, a, make_pdf(["Experiencia con FastAPI"]), name="cv.pdf")
    async with app.state.sessionmaker() as s:
        retriever = KnowledgeRetriever(search=_search(app, s), user_id=UUID(a["user"]["id"]), k=3)
        docs = await retriever.ainvoke("FastAPI")
    assert docs
    assert docs[0].metadata["source"] == "cv.pdf#p1"
    assert docs[0].metadata["kind"] == "cv"
    assert "FastAPI" in docs[0].page_content
